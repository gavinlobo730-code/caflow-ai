// A TASK MADE FROM A TEMPLATE GOES TO THE PERSON CHOSEN FOR IT (POST-A-033).
//
// The dialog has always had a place to keep who the task is for and never a box to choose them, and the name it would have sent them under was not the server's. This
// drives the box: the firm's people are offered, the request carries the server's own names, and with nobody chosen it says nothing about a person at all.
import { ok } from "../stub.mjs";
import { expectWrites } from "../kit.mjs";
import { openTaskFromTemplate } from "./dates.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "task-from-template";
const AT = /api\/task-templates\/tt-1\/instantiate$/;
const PEOPLE = [{ id: "u-asha", full_name: "Asha Rao", email: "asha@demo.test", role: "Manager", is_active: true, can_be_given_work: true }];

const people = (stub) => stub.route({ method: "GET", re: /api\/team\/people/, reply: () => ok({ people: PEOPLE }) });

async function make(env) {
  await env.page.getByRole("button", { name: "Create Task", exact: true }).click();
  await expectWrites(env.stub, AT, 1, "the task was not made once", "POST");
  return JSON.parse(env.stub.writesTo(AT, "POST")[0].body);
}

export const scenarios = [
  {
    id: "the-person-chosen-is-sent",
    title: "The person chosen in Assign to is sent under the server's own name for them",
    async run(env) {
      people(env.stub);
      await openTaskFromTemplate(env);
      await env.page.getByLabel("Assign to", { exact: true }).selectOption({ label: "Asha Rao" });
      const sent = await make(env);
      if (sent.assignee_id !== "u-asha" || sent.client_id !== CLIENT_ID || "assigned_to" in sent) throw new Error(`sent ${JSON.stringify(sent)}`);
    },
  },
  {
    id: "nobody-chosen-says-nothing",
    title: "With nobody chosen the task is made for nobody yet",
    async run(env) {
      people(env.stub);
      await openTaskFromTemplate(env);
      const sent = await make(env);
      if ("assignee_id" in sent) throw new Error(`sent ${JSON.stringify(sent)}`);
    },
  },
];
