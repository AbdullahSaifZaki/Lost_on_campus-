// Auth0 hosted sign-in. Tokens stay in memory (the SDK's default cache), so a
// full page reload signs in again silently through Auth0's session.
import { config } from "./config.js";

let client = null;
const officer = new URLSearchParams(location.search).get("view") === "officer";

export function isConfigured() {
  if (config.demo) return true;
  const { domain, clientId, audience } = config.auth0;
  return Boolean(domain && clientId && audience);
}

export async function initAuth() {
  if (config.demo) return true;
  if (!window.auth0 || typeof window.auth0.createAuth0Client !== "function") {
    throw new Error("sdk-missing");
  }
  client = await window.auth0.createAuth0Client({
    domain: config.auth0.domain,
    clientId: config.auth0.clientId,
    authorizationParams: {
      audience: config.auth0.audience,
      redirect_uri: window.location.origin + window.location.pathname,
    },
  });
  const query = new URLSearchParams(window.location.search);
  if (query.has("code") && query.has("state")) {
    const result = await client.handleRedirectCallback();
    const target = result?.appState?.returnTo || "#/";
    window.history.replaceState({}, document.title, window.location.pathname + target);
  }
  return client.isAuthenticated();
}

export function signIn() {
  if (config.demo) return window.location.reload();
  return client.loginWithRedirect({ appState: { returnTo: window.location.hash || "#/" } });
}

export function signOut() {
  return client.logout({
    logoutParams: { returnTo: window.location.origin + window.location.pathname },
  });
}

export function getToken() {
  if (config.demo) return officer ? "demo-officer" : "demo-campus";
  return client.getTokenSilently();
}

export async function getProfile() {
  if (config.demo) return { name: officer ? "Mehmet Kaya" : "Elif Yılmaz" };
  const user = await client.getUser();
  return { name: user?.name || user?.nickname || user?.email || "" };
}
