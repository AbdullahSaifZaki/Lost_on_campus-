// Thin client for the Lost on Campus API. Every call carries the bearer token.
// Error bodies are fixed, safe messages from the API; show them as plain text.
import { config } from "./config.js";
import { getToken } from "./auth.js";

export class ApiError extends Error {
  constructor(status, detail, issues = []) {
    super(detail);
    this.status = status;
    this.detail = detail;
    this.issues = issues;
  }
}

const FALLBACK = {
  401: "Your session has ended. Sign in again.",
  403: "You don't have access to this.",
  404: "This record isn't available.",
  409: "This changed since you opened it. Refresh and try again.",
  413: "The photo is larger than 10 MB.",
  415: "Use a JPEG, PNG or WebP photo.",
  422: "Check the highlighted fields.",
  429: "Too many changes at once. Wait a moment and try again.",
};

async function request(method, path, { json, form, query, headers = {} } = {}) {
  const url = new URL(config.apiBase + path, window.location.href);
  for (const [key, value] of Object.entries(query || {})) {
    if (value !== undefined && value !== null && value !== "") url.searchParams.set(key, value);
  }
  const init = { method, headers: { ...headers, Authorization: `Bearer ${await getToken()}` } };
  if (json !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(json);
  } else if (form) {
    init.body = form;
  }
  let response;
  try {
    response = await fetch(url, init);
  } catch {
    throw new ApiError(0, "Can't reach the service. Check your connection and retry.");
  }
  const type = response.headers.get("content-type") || "";
  const body = type.includes("application/json") ? await response.json().catch(() => null) : null;
  if (!response.ok) {
    const issues = Array.isArray(body?.issues) ? body.issues : [];
    const detail =
      (typeof body?.detail === "string" && body.detail) ||
      FALLBACK[response.status] ||
      "The service is unavailable. Please retry.";
    throw new ApiError(response.status, detail, issues);
  }
  if (type.startsWith("image/")) return response.blob();
  return body;
}

export const api = {
  me: () => request("GET", "/me"),
  options: () => request("GET", "/reports/options"),
  reports: (query) => request("GET", "/reports", { query }),
  report: (id) => request("GET", `/reports/${id}`),
  deleteReport: (id) => request("DELETE", `/reports/${id}`),
  activity: (id) => request("GET", `/reports/${id}/activity`),
  photo: (id, revision) => request("GET", `/reports/${id}/revisions/${revision}/photo`),
  uploadPhoto(file) {
    const form = new FormData();
    form.append("file", file);
    return request("POST", "/photos", { form });
  },
  createDraft: (body, key) =>
    request("POST", "/reports/drafts", { json: body, headers: { "Idempotency-Key": key } }),
  startEdit: (id, approvedRevisionId) =>
    request("POST", `/reports/${id}/drafts`, { json: { approved_revision_id: approvedRevisionId } }),
  review: (id, revision) => request("POST", `/reports/${id}/drafts/${revision}/review`),
  save: (id, revision, body, preserveAttributes = false) =>
    request("PUT", `/reports/${id}/drafts/${revision}`, {
      json: body, query: preserveAttributes ? { preserve_attributes: true } : undefined,
    }),
  approve: (id, revision, body) =>
    request("POST", `/reports/${id}/drafts/${revision}/approve`, { json: body }),
  classify: (id, revision, body) =>
    request("PUT", `/reports/${id}/drafts/${revision}/classification`, { json: body }),
  moveItem: (id, location) =>
    request("PUT", `/reports/${id}/custody`, { json: { custody_location: location } }),
  retryEmbedding: (id, revision) =>
    request("POST", `/reports/${id}/revisions/${revision}/embedding/retry`),
  candidates: (id) => request("GET", `/reports/${id}/candidates`),
  decide: (body) => request("POST", "/matches", { json: body }),
  matches: (query) => request("GET", "/matches", { query }),
  match: (id) => request("GET", `/matches/${id}`),
  recordReturn: (id, body) => request("PUT", `/matches/${id}/return`, { json: body }),
  notifications: (query) => request("GET", "/notifications", { query }),
  markRead: (id) => request("PUT", `/notifications/${id}/read`),
};
