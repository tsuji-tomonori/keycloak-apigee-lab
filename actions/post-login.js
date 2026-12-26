// Local example. Only copy the attributes your API needs.
exports.onExecutePostLogin = async (event, api) => {
  const ns = 'https://hr.example.test/';
  const client = event.client.metadata || {};
  const managed = event.user.app_metadata || {};
  const prefs = event.user.user_metadata || {};
  if (client.system_code) api.accessToken.setCustomClaim(ns + 'system_code', client.system_code);
  if (client.tier) api.accessToken.setCustomClaim(ns + 'tier', client.tier);
  if (event.user.cost_center) api.accessToken.setCustomClaim(ns + 'cost_center', event.user.cost_center);
  if (managed.region) api.accessToken.setCustomClaim(ns + 'region', managed.region);
  if (managed.approval_limit !== undefined)
    api.accessToken.setCustomClaim(ns + 'approval_limit', managed.approval_limit);
  if (prefs.language) api.idToken.setCustomClaim(ns + 'language', prefs.language);
};
