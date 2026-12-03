// POST /api/subscribe: keeps a reader's email address in the project's private Blob store,
// `via-forms`, under subscribers/. A new address emails the team and welcomes the reader (_email.js);
// the same address again sends nothing. The rules are in _forms.js.
import { BlobNotFoundError, head, put } from "@vercel/blob";
import { send, subscriberAlert, welcome } from "./_email.js";
import { receive, subscription } from "./_forms.js";

async function known(pathname) {
  try {
    await head(pathname);
    return true;
  } catch (error) {
    if (error instanceof BlobNotFoundError) return false;
    throw error;
  }
}

const keep = async (pathname, body) => {
  const again = await known(pathname);
  await put(pathname, body, { access: "private", contentType: "application/json", addRandomSuffix: false, allowOverwrite: true });
  const record = JSON.parse(body);
  if (!again) send(process.env, subscriberAlert(record), welcome(record));
};

export default {
  fetch: (request) => receive(request, subscription, keep, "subscribed"),
};
