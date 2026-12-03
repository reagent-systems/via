// The emails a submission sends, from the Gmail account in GMAIL_USER with its app password
// GMAIL_APP_PASSWORD, as reagent-expo sends its own. Each alert goes to that account and to every
// address in NOTIFY_TO (separated by spaces or commas); a new subscriber also gets a welcome. With
// no account set, nothing is sent and the forms work as before. A failed email never fails the
// form: the file is already kept, and the error goes to the function's log.
import { waitUntil } from "@vercel/functions";

const HOME = "https://via.computer";
const GALLERY = "https://made.via.computer";

const line = (text, most) => String(text ?? "").replace(/\s+/g, " ").trim().slice(0, most);

export function team(vars) {
  const to = [vars.GMAIL_USER, ...(vars.NOTIFY_TO || "").split(/[\s,;]+/)].map((a) => (a || "").trim()).filter(Boolean);
  return [...new Set(to)];
}

export function feedbackAlert(record) {
  return {
    subject: `Via feedback: ${line(record.message, 60)}`,
    replyTo: record.email || undefined,
    text: [
      record.message,
      "",
      `Email: ${record.email || "none"}`,
      `Page: ${HOME}${record.page}`,
      `Time: ${record.at}`,
    ].join("\n"),
  };
}

export function subscriberAlert(record) {
  return {
    subject: `New Via subscriber: ${record.email}`,
    replyTo: record.email,
    text: [`Email: ${record.email}`, `Page: ${HOME}${record.page}`, `Time: ${record.at}`].join("\n"),
  };
}

export function welcome(record) {
  return {
    to: record.email,
    subject: "You're subscribed to Via",
    text: ["Thanks for subscribing to Via.", "", HOME].join("\n"),
  };
}

export function boardAlert(board) {
  return {
    subject: `New board on made.via.computer: ${line(board.name, 80)}`,
    text: [
      `${board.name} by ${board.owner.login}`,
      board.summary || "",
      "",
      `Repository: https://github.com/${board.repo}/tree/${board.ref}/${board.path}`,
      `Page: ${GALLERY}/b/${board.id}`,
      `Time: ${board.created}`,
    ]
      .filter((l, i) => l || i !== 1)
      .join("\n"),
  };
}

// Sends each message after the answer has gone back to the browser. A message with no `to` is an
// alert for the team.
export function send(vars, ...messages) {
  const user = vars.GMAIL_USER;
  const pass = vars.GMAIL_APP_PASSWORD;
  if (!user || !pass) return;
  const work = (async () => {
    const { default: nodemailer } = await import("nodemailer");
    const mail = nodemailer.createTransport({ service: "gmail", auth: { user, pass } });
    for (const message of messages) {
      try {
        await mail.sendMail({ from: { name: "Via", address: user }, to: message.to || team(vars), ...message });
      } catch (error) {
        console.error(`email "${message.subject}": ${error.message}`);
      }
    }
  })().catch((error) => console.error(`email: ${error.message}`));
  waitUntil(work);
}
