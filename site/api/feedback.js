// POST /api/feedback: keeps a reader's suggestion in the project's private Blob store, `via-forms`,
// under feedback/, and emails it to the team (_email.js). The rules are in _forms.js.
import { put } from "@vercel/blob";
import { feedbackAlert, send } from "./_email.js";
import { receive, suggestion } from "./_forms.js";

const keep = async (pathname, body) => {
  await put(pathname, body, { access: "private", contentType: "application/json", addRandomSuffix: false });
  send(process.env, feedbackAlert(JSON.parse(body)));
};

export default {
  fetch: (request) => receive(request, suggestion, keep, "sent"),
};
