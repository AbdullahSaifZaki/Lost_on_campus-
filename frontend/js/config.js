// Deployment settings. These values are public: they ship to every browser.
// Never put secrets here.
export const config = Object.freeze({
  // API origin without a trailing slash. Empty means the same origin as this page.
  // Local development: "http://127.0.0.1:8000" (add this page's origin to the
  // API's CORS_ORIGINS).
  apiBase: "http://127.0.0.1:8000",

  // Auth0 single-page application settings.
  auth0: {
    domain: "", // e.g. "your-tenant.eu.auth0.com"
    clientId: "",
    audience: "", // must equal the API's AUTH0_AUDIENCE
  },
});
