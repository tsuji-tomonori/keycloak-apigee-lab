"""Ephemeral credentials. Private keys stay in the container."""

import datetime as dt
import ipaddress
import json
import os
import secrets
import tempfile
from pathlib import Path

import jwt
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

ORIGIN = "https://localhost:4443"
ISS = ORIGIN + "/"
MGT = ISS + "api/v2/"
DIRECTORY = Path(tempfile.mkdtemp(prefix="lab-tls-"))
SIGNER = rsa.generate_private_key(public_exponent=65537, key_size=2048)
KID = secrets.token_hex(12)
JWK = {
    **json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(SIGNER.public_key())),
    "use": "sig",
    "alg": "RS256",
    "kid": KID,
}
SECRET = secrets.token_urlsafe(40)
GOOGLE = secrets.token_urlsafe(40)


def tls():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .add_extension(
            x509.ExtendedKeyUsage([x509.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .sign(key, hashes.SHA256())
    )
    keyfile = DIRECTORY / "key.pem"
    keyfile.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    crt = DIRECTORY / "localhost.pem"
    crt.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    with tempfile.NamedTemporaryFile("w", dir="/tmp", delete=False) as f:
        json.dump(
            {
                "AUTH0_DOMAIN": "localhost:4443",
                "AUTH0_CLIENT_ID": "local-provisioner",
                "AUTH0_CLIENT_SECRET": SECRET,
                "APIGEE_BASE_URL": ORIGIN,
                "APIGEE_ORG": "lab",
                "APIGEE_TOKEN": GOOGLE,
                "cert": crt.read_text(),
            },
            f,
        )
    os.replace(f.name, "/tmp/lab-management.json")
    return str(crt), str(keyfile)
