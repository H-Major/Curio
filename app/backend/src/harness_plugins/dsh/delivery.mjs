// Per-launch Cordis plugin. Forward lifecycle facts only, never labels, output or prompts.
export const name = "curio-delivery";
export const inject = ["jobs"];

function notify(sessionId, update) {
  process.stdout.write(JSON.stringify({
    jsonrpc: "2.0", method: "session/update",
    params: {sessionId, update: {sessionUpdate: "cn.curio/delivery", ...update}},
  }) + "\n");
}

export function apply(ctx) {
  const sessions = new Map();
  ctx.jobs.events.subscribe({owners: "scope"}, ({type, job}) => {
    if (!job?.owner || (type !== "registered" && type !== "settled")) return;
    const owner = job.owner;
    if (type === "registered") {
      if (!sessions.has(owner)) sessions.set(owner, new Map());
      sessions.get(owner).set(job.id, null);
      notify(owner, {started: job.id});
    } else if (sessions.get(owner)?.has(job.id)) {
      sessions.get(owner).set(job.id,
        job.status !== "completed" || (job.exitCode != null && job.exitCode !== 0));
    }
  });

  ctx.on("session/event", (session, event) => {
    if (event.type !== "turn/end") return;
    const jobs = sessions.get(session.id);
    if (!jobs) return;
    const results = [];
    for (const [id, failed] of jobs) {
      if (failed === null) continue;
      jobs.delete(id);
      results.push({id, failed: failed || event.data.reason.kind !== "completed"});
    }
    if (!jobs.size) sessions.delete(session.id);
    // ACP converts the committed assistant message to updates on a promise chain.
    if (results.length) setImmediate(() => notify(session.id, {results}));
  });
}
