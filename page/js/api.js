// Client for the upload API.

export class ApiError extends Error {
  constructor(status, code, message, extra = {}) {
    super(message);
    this.status = status;
    this.code = code; // code of the API, or "network" if there was no answer
    this.fields = extra.fields ?? {};
    this.size = extra.size;
    this.retryAfter = extra.retry_after; // seconds
  }
}

export async function send(url, options = {}) {
  let response;
  try {
    response = await fetch(url, { credentials: "omit", cache: "no-store", ...options });
  } catch {
    throw new ApiError(0, "network", "There is no connection to the server.");
  }
  if (response.ok) return response;
  const body = await response.json().catch(() => ({}));
  throw new ApiError(
    response.status,
    body.error ?? (response.status >= 500 ? "unavailable" : "unknown"),
    body.message ?? "The server could not process the request.",
    body
  );
}

export async function json(response) {
  try {
    return await response.json();
  } catch {
    throw new ApiError(0, "network", "The answer of the server was incomplete.");
  }
}

export function createClient({ api, key }) {
  const call = (path, { headers, ...options } = {}) =>
    send(api + path, { ...options, headers: { "X-Upload-Key": key, ...headers } });
  const post = async (path, body) =>
    json(await call(path, body === undefined
      ? { method: "POST" }
      : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }));

  return {
    config: async () => json(await call("/config")),
    jingle: async (name) => (await call(`/jingles/${encodeURIComponent(name)}`)).blob(),
    createUpload: (body) => post("/uploads", body),
    // The signal stops the request when the upload is cancelled.
    putAudio: async (id, offset, part, signal) =>
      json(await call(`/uploads/${id}/audio?offset=${offset}`, {
        method: "PUT",
        headers: { "Content-Type": "application/octet-stream" },
        body: part,
        signal
      })),
    putCover: async (id, file, signal) =>
      json(await call(`/uploads/${id}/cover`, { method: "PUT", headers: { "Content-Type": file.type }, body: file, signal })),
    finish: (id) => post(`/uploads/${id}/finish`),
    status: async (id) => json(await call(`/uploads/${id}`)),
    edit: (id, body) => post(`/uploads/${id}/edit`, body),
    // Asks the station to delete a published show, to withdraw one that is not published yet,
    // or to discard an unfinished upload.
    remove: (id, body) => post(`/uploads/${id}/delete`, body),
    // The schedule is public and gets no key.
    schedule: async () => json(await send(`${new URL(api).origin}/schedule/previous?limit=200`))
  };
}
