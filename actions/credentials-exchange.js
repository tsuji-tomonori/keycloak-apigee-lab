exports.onExecuteCredentialsExchange = async (event, api) => {
  const ns = 'https://hr.example.test/';
  const meta = event.client.metadata || {};
  if (meta.system_code) api.accessToken.setCustomClaim(ns + 'system_code', meta.system_code);
  if (meta.tier) api.accessToken.setCustomClaim(ns + 'tier', meta.tier);
};
