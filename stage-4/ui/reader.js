// Reading one dossier: latest read wins.
import { getDossier } from "./api.js";

/**
 * Reads are numbered as they start. One is applied only if no later-started read has been
 * applied, and never when it started before the last `discard()`.
 */
export function reader(ctx, domain, apply, failed) {
  let started = 0;
  let applied = 0;
  let floor = 1;
  return {
    discard() { floor = started + 1; },
    async read() {
      const seq = ++started;
      const answer = await getDossier(domain);
      if (!ctx.alive() || seq < floor || seq < applied) return;
      if (answer.status === 401) { ctx.expired(); return; }
      if (answer.status === 200 && answer.body.fields) {
        applied = seq;
        apply(answer.body);
      } else if (answer.status === 404 || answer.status === 422) {
        applied = seq;
        apply(null);
      } else {
        failed();
      }
    },
  };
}
