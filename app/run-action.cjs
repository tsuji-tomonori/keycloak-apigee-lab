// Only the two locally mounted, trusted modules may run. No uploaded JS.
const { readFileSync } = require('node:fs');
const event = JSON.parse(readFileSync(0, 'utf8'));
const claims = {access: Object.create(null), id: Object.create(null)};
const token = (dest) => ({
  setCustomClaim(name, value) {
    if (typeof name !== 'string' || !name || value === undefined) throw Error('Invalid claim');
    claims[dest][name] = value;
  },
});
const deny = () => { throw Error('Access denied by local Action'); };
const api = {accessToken:token('access'),access:{deny}};
if (event.user) api.idToken = token('id');
async function run() {
  if (event.user) await require('../actions/post-login.js').onExecutePostLogin(event, api);
  else await require('../actions/credentials-exchange.js').onExecuteCredentialsExchange(event, api);
  process.stdout.write(JSON.stringify(claims));
}
console.log = () => {};
run().catch(() => {process.exitCode=1});
