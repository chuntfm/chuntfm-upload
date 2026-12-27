// Client for the admin part of the API. The session token stays in this closure.
import { json, send } from "../../js/api.js";

export function createClient({ api, key }) {
  let session = null;
  const call = async (path, method = "GET", body = undefined, headers = { "X-Admin-Session": session }) =>
    json(await send(`${api}/admin/${path}`, {
      method,
      headers: { ...headers, ...(body && { "Content-Type": "application/json" }) },
      ...(body && { body: JSON.stringify(body) })
    }));

  return {
    async login(proof) {
      const { session: token, ...answer } = await call("login", "POST", { proof }, { "X-Admin-Key": key });
      session = token;
      return answer;
    },
    logout: () => call("logout", "POST"),
    overview: () => call("overview"),
    dismiss: (handle) => call("messages/dismiss", "POST", { handle }),
    decide: (body) => call("decisions", "POST", body),
    hosts: () => call("hosts"),
    addHost: (body) => call("hosts", "POST", body),
    changeHost: (body) => call("hosts", "PUT", body),
    link: (name) => call("hosts/link", "POST", { name }),
    renew: (name) => call("hosts/renew", "POST", { name }),
    revoke: (name) => call("hosts/revoke", "POST", { name }),
    sendLink: (name, mail) => call("hosts/send", "POST", { name, mail })
  };
}
