"use client";
import { Fragment, useCallback, useEffect, useState } from "react";
import { call, fmt, fmtDate, getToken, setToken, IS_DEV, SESSION_ENDED } from "@/lib/api";
import { Loading, LoadError, useLoad } from "../ui";

type View = "worklist" | "alerts" | "tasks" | "patient" | "rules" | "governance" | "audit";
const CLINICAL = ["nurse", "resident", "surgeon", "anaesthesiologist", "dietitian", "physiotherapist", "pharmacist", "coordinator"];
const Tier = ({ t }: { t: string }) => <span className={`tier ${t}`}>{t}</span>;

export default function Portal() {
  const [token, setTok] = useState<string | null>(null);
  const [me, setMe] = useState<any>(null);
  const [err, setErr] = useState("");
  const [stale, setStale] = useState(false);
  const [ended, setEnded] = useState(false);
  const [view, setView] = useState<View>("worklist");
  const [ep, setEp] = useState<string | null>(null);
  const [alertId, setAlertId] = useState<string | null>(null);
  const [counts, setCounts] = useState<{ alerts: number; tasks: number }>({ alerts: 0, tasks: 0 });

  useEffect(() => { setTok(getToken("staff")); }, []);
  const out = useCallback(() => { setToken("staff", null); setTok(null); setMe(null); setEp(null); setAlertId(null); setView("worklist"); }, []);
  useEffect(() => {
    const onEnd = (e: Event) => { if ((e as CustomEvent).detail === token) { out(); setEnded(true); } };
    window.addEventListener(SESSION_ENDED, onEnd);
    return () => window.removeEventListener(SESSION_ENDED, onEnd);
  }, [token, out]);
  const loadMe = useCallback(() => {
    if (!token) return;
    setErr("");
    call("/me", { token }).then((m) => {
      setMe(m);
      if (!CLINICAL.includes(m.role)) setView(m.role === "governance_lead" ? "rules" : "audit");
    }).catch((e) => setErr(e.message));
  }, [token]);
  useEffect(() => { loadMe(); }, [loadMe]);
  useEffect(() => {
    if (!token || !me || !CLINICAL.includes(me.role)) return;
    const tick = () => Promise.all([call("/alerts", { token }), call("/tasks", { token })])
      .then(([a, t]) => setCounts({ alerts: a.filter((x: any) => x.state === "delivered").length, tasks: t.filter((x: any) => x.mine).length })).then(() => setStale(false))
      .catch(() => setStale(true));
    tick();
    const id = setInterval(tick, 30000);
    return () => clearInterval(id);
  }, [token, me, view, out]);

  if (!token) return <Login ended={ended} onToken={(t) => { setEnded(false); setToken("staff", t); setTok(t); }} />;
  if (!me) return <div className="cl-main">{err ? <LoadError message={err} retry={loadMe}><button className="btn" onClick={out}>Sign in again</button></LoadError> : <Loading className="" />}</div>;
  const clinical = CLINICAL.includes(me.role);
  const gov = ["governance_lead", "administrator"].includes(me.role);
  const auditRole = ["governance_lead", "it_security", "dpo"].includes(me.role);
  const openPatient = (id: string) => { setEp(id); setView("patient"); };
  const openAlert = (id: string) => { setAlertId(id); setView("alerts"); };
  const nav: [View, string, number?][] = [
    ...(clinical ? [["worklist", "Worklist"], ["alerts", "Alerts", counts.alerts], ["tasks", "Tasks", counts.tasks]] as any : []),
    ...(ep && clinical ? [["patient", "Patient record"]] as any : []),
    ["rules", "Rules library"],
    ...(gov ? [["governance", "Service safety"]] as any : []),
    ...(auditRole ? [["audit", "Audit trail"]] as any : []),
  ];
  return (
    <div className="cl">
      <aside className="cl-side">
        <div className="brand">PRAANA<small>CLINICAL CONTINUITY</small></div>
        {nav.map(([k, label, n]) => (
          <button key={k} className="cl-nav" aria-current={view === k ? "page" : undefined} onClick={() => { setView(k); if (k === "alerts") setAlertId(null); }}>
            {label}{n ? <span className="count">{n}</span> : null}</button>))}
        <div className="cl-who">{me.name}<br />{me.role.replace(/_/g, " ")}<br /><button className="btn" style={{ marginTop: 8 }} onClick={out}>Sign out</button>
          <p style={{ marginTop: 10 }}>Synthetic data only. Decision support – clinical judgement remains with the treating team.</p></div>
      </aside>
      <main className="cl-main">
        {stale && <div className="banner danger" role="alert"><b>Alert and task counts are not updating.</b> PRAANA cannot reach the server. Do not rely on this screen until this message clears.</div>}
        {view === "worklist" && <Worklist token={token} open={openPatient} />}
        {view === "alerts" && (alertId ? <AlertDetail token={token} id={alertId} role={me.role} back={() => setAlertId(null)} openPatient={openPatient} /> : <AlertInbox token={token} open={openAlert} />)}
        {view === "tasks" && <Tasks token={token} openPatient={openPatient} />}
        {view === "patient" && ep && <PatientRecord token={token} id={ep} role={me.role} openAlert={openAlert} />}
        {view === "rules" && <Rules token={token} role={me.role} />}
        {view === "governance" && <Governance token={token} role={me.role} />}
        {view === "audit" && <Audit token={token} />}
      </main>
    </div>
  );
}

// ----------------------------------------------------------- login (password + TOTP)
function Login({ ended, onToken }: { ended: boolean; onToken: (t: string) => void }) {
  const [u, setU] = useState(IS_DEV ? "nurse1" : "");
  const [pw, setPw] = useState("");
  const [totp, setTotp] = useState("");
  const [err, setErr] = useState("");
  const fill = async () => {
    try { setTotp((await call(`/auth/dev/totp/${u}`)).totp); } catch (e: any) { setErr(e.message); }
  };
  const go = async (e: React.FormEvent) => {
    e.preventDefault(); setErr("");
    try { onToken((await call("/auth/staff/login", { body: { username: u, password: pw, totp } })).token); } catch (e: any) { setErr(e.message); }
  };
  return (
    <div className="login"><form onSubmit={go}>
      <div className="brand" style={{ color: "#0f5257" }}>PRAANA<small>Staff sign-in · multi-factor</small></div>
      {ended && <div className="banner warn" role="status" style={{ margin: 0 }}>Your session has ended. Staff sessions close after a short time for safety. Please sign in again.</div>}
      <label>Username<input className="in" value={u} onChange={(e) => setU(e.target.value)} autoComplete="username" /></label>
      <label>Password<input className="in" type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="current-password" /></label>
      <label>Authenticator code<input className="in" inputMode="numeric" maxLength={6} value={totp} onChange={(e) => setTotp(e.target.value.replace(/\D/g, ""))} /></label>
      <button className="btn primary" type="submit">Sign in</button>
      {err && <p className="error" role="alert">{err}</p>}
      {IS_DEV && <div className="dev">Demonstration build, synthetic accounts only: nurse1, resident1, surgeon1, anaes1, diet1, physio1, pharm1, nav1. The password is set by whoever runs this deployment.
        <button type="button" className="btn" style={{ marginLeft: 6 }} onClick={fill}>Fill dev TOTP</button></div>}
    </form></div>
  );
}

// ----------------------------------------------------------- worklist
function Worklist({ token, open }: any) {
  const { data, error, reload } = useLoad<any[]>(() => call("/episodes", { token }), [token]);
  useEffect(() => { const id = setInterval(reload, 60000); return () => clearInterval(id); }, [reload]);
  const head = <div className="cl-head"><div><h1>My patients</h1><p>Assigned episodes. Emergency answers first, then highest open alert, then patients who reported a problem.</p></div><button className="btn" onClick={reload}>Refresh</button></div>;
  if (error) return <>{head}<LoadError message={error} retry={reload} /></>;
  if (!data) return <>{head}<Loading className="" /></>;
  const rows = data;
  const flagged = rows.filter((r) => r.attention?.length);
  return (<>
    {head}
    {flagged.length > 0 && <div className="panel"><h2>Patients requiring attention</h2>
      <p className="muted" style={{ marginTop: 0 }}>What patients themselves reported. PRAANA has not assessed or graded it.</p>
      {flagged.map((r) => <div key={r.id} className={`banner ${r.emergency_open || r.open_alerts.RED ? "danger" : "warn"}`} style={{ display: "flex", justifyContent: "space-between", gap: 12, marginBottom: 8 }}>
        <span><b>{r.name}</b> · {r.attention.join(" · ")}<br /><span className="muted">{r.last_checkin ? `Last check-in ${fmt(r.last_checkin.at)} by ${r.last_checkin.by}` : "No check-in yet"}</span></span>
        <button className="btn" onClick={() => open(r.id)}>Open record</button></div>)}</div>}
    <div className="panel"><table className="t"><thead><tr><th>Patient</th><th>MRN</th><th>Status</th><th>Surgery</th><th>POD</th><th>Pathways</th><th>Last check-in</th><th>Open alerts</th><th>Questions</th><th>Biggest worry</th></tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.id} className="click" onClick={() => open(r.id)}>
          <td><button className="link" onClick={(e) => { e.stopPropagation(); open(r.id); }}>{r.name}</button></td><td className="mono">{r.mrn}</td><td>{r.status}</td><td>{fmtDate(r.surgery_date)}</td><td>{r.pod ?? "—"}</td>
          <td className="muted">{r.families.join(", ") || "—"}</td>
          <td>{r.last_checkin ? fmt(r.last_checkin.at) : <span className="muted">none yet</span>}</td>
          <td>{Object.entries(r.open_alerts).map(([t, n]: any) => <span key={t} className={`tier ${t}`} style={{ marginRight: 4 }}>{t} {n}</span>)}</td>
          <td>{r.open_questions || ""}</td><td className="muted">{r.top_concern || ""}</td></tr>))}
        {!rows.length && <tr><td colSpan={10} className="muted">No assigned episodes.</td></tr>}</tbody></table></div>
  </>);
}

// ----------------------------------------------------------- alert inbox + detail
function AlertInbox({ token, open }: any) {
  const [state, setState] = useState("open");
  const { data, error, reload } = useLoad<any[]>(() => call("/alerts", { token, query: { state } }), [token, state]);
  const rows = data || [];
  return (<>
    <div className="cl-head"><div><h1>Alert inbox</h1><p>Viewing an alert does not acknowledge it. Every alert needs a named human closure.</p></div>
      <select className="in" style={{ width: 160 }} value={state} onChange={(e) => setState(e.target.value)}><option value="open">Open</option><option value="all">All</option></select></div>
    {error && <LoadError message={error} retry={reload} />}{!error && !data && <Loading className="" />}
    {data && <div className="panel"><table className="t"><thead><tr><th>Tier</th><th>Alert</th><th>Patient</th><th>Rule</th><th>Owner → backup</th><th>Due</th><th>State</th><th>Escalation</th></tr></thead>
      <tbody>{rows.map((a) => {
        const overdue = a.state === "delivered" && a.due_at && new Date(a.due_at) < new Date();
        return <tr key={a.id} className="click" onClick={() => open(a.id)}>
          <td><Tier t={a.tier} /></td><td><b>{a.title}</b><br /><span className="mono muted">{a.alt_id}</span></td><td>{a.patient}<br /><span className="mono muted">{a.mrn}</span></td>
          <td className="mono">{a.rule_id} v{a.rule_version}</td><td>{a.owner_role} → {a.backup_role}</td>
          <td style={overdue ? { color: "var(--red)", fontWeight: 700 } : {}}>{fmt(a.due_at)}{overdue ? " · overdue" : ""}</td>
          <td>{a.state.replace(/_/g, " ")}</td><td>{a.escalation_level > 0 ? `L${a.escalation_level} · ${a.escalated_to}` : "—"}</td></tr>;
      })}{!rows.length && <tr><td colSpan={8} className="muted">No alerts. Alerts are raised only by clinical rules your governance lead has approved and activated.</td></tr>}</tbody></table></div>}
  </>);
}

function AlertDetail({ token, id, role, back, openPatient }: any) {
  const [a, setA] = useState<any>(null);
  const [states, setStates] = useState<string[]>([]);
  const [action, setAction] = useState("");
  const [utc, setUtc] = useState(false);
  const [close, setClose] = useState({ closure_state: "", outcome: "", patient_informed: false });
  const [err, setErr] = useState("");
  const load = () => { setErr(""); call(`/alerts/${id}`, { token }).then(setA).catch((e) => setErr(e.message)); call("/alerts-meta/closure-states").then(setStates).catch((e) => setErr(e.message)); };
  useEffect(() => { load(); }, [id]);
  const run = async (fn: () => Promise<any>) => { setErr(""); try { setA(await fn()); } catch (e: any) { setErr(e.message); } };
  if (!a) return err ? <LoadError message={err} retry={load}><button className="btn" onClick={back}>← Inbox</button></LoadError> : <Loading className="" />;
  const canClose = role !== "coordinator";
  return (<>
    <div className="cl-head"><div><button className="btn" onClick={back}>← Inbox</button>
      <h1 style={{ marginTop: 10 }}><Tier t={a.tier} /> {a.title}</h1>
      <p><span className="mono">{a.alt_id}</span> · <a href="#" onClick={(e) => { e.preventDefault(); openPatient(a.episode_id); }}>{a.patient} ({a.mrn})</a></p></div>
      <span className="chip" style={{ fontSize: 13 }}>{a.state.replace(/_/g, " ")}</span></div>
    {err && <div className="panel error">{err}</div>}
    <div className="grid2">
      <div className="panel"><h2>Why this alert fired</h2>
        <dl className="kv">
          <dt>Triggering data</dt><dd className="mono">{Object.entries(a.trigger_data).map(([k, v]) => <div key={k}>{k}: {JSON.stringify(v)}</div>)}</dd>
          <dt>Rule</dt><dd><span className="mono">{a.rule_id} v{a.rule_version}</span> – {a.rule?.name}</dd>
          <dt>Logic</dt><dd>{a.rule?.logic}</dd>
          <dt>Evidence</dt><dd>Class {a.rule?.evidence_class} · {a.rule?.grade} · <span className="mono">{a.rule?.refs}</span> {a.rule?.locator}</dd>
          <dt>Local parameters</dt><dd className="mono">{Object.entries(a.rule?.parameters || {}).map(([k, p]: any) => <div key={k}>{k} = {JSON.stringify(p?.value)} {p?.unit || ""}{p?.local ? " (local)" : ""}</div>)}</dd>
          <dt>Approved</dt><dd>{a.rule?.approved_by ? `${a.rule.protocol}` : "—"}</dd>
          <dt>Clinician message</dt><dd>{a.clinician_message}</dd>
          <dt>Patient was told</dt><dd>{a.patient_message || "—"}</dd>
        </dl></div>
      <div className="panel"><h2>Ownership and response</h2>
        <dl className="kv">
          <dt>Severity</dt><dd><Tier t={a.tier} /></dd>
          <dt>Owner</dt><dd>{a.owner_role}</dd><dt>Backup</dt><dd>{a.backup_role}</dd>
          <dt>Due</dt><dd>{fmt(a.due_at)}</dd>
          <dt>Acknowledged</dt><dd>{a.acknowledged_at ? `${fmt(a.acknowledged_at)} · ${a.acknowledged_by}` : "Not yet"}</dd>
          <dt>Escalation</dt><dd>Level {a.escalation_level} · now with {a.escalated_to}</dd>
          <dt>Expected action</dt><dd>{a.rule?.action}</dd>
          <dt>Closure requires</dt><dd>{a.rule?.closure}</dd>
          <dt>Outcome</dt><dd>{a.outcome || "—"}</dd>
          <dt>Closed</dt><dd>{a.closed_at ? `${fmt(a.closed_at)} · ${a.closure_state} · ${a.closed_by}` : "Open"}</dd>
        </dl></div>
    </div>
    {a.state !== "closed" && <div className="grid3">
      <div className="panel"><h2>1 · Acknowledge</h2><p className="muted">Records you, by name, as having taken responsibility.</p>
        <button className="btn primary" disabled={a.state !== "delivered"} onClick={() => run(() => call(`/alerts/${id}/acknowledge`, { token, method: "POST" }))}>Acknowledge</button></div>
      <div className="panel"><h2>2 · Record action</h2>
        <textarea className="in" rows={3} value={action} onChange={(e) => setAction(e.target.value)} placeholder="Action taken (e.g. called patient, advised…)" />
        <label style={{ display: "block", margin: "6px 0" }}><input type="checkbox" checked={utc} onChange={(e) => setUtc(e.target.checked)} /> Unable to contact</label>
        <button className="btn primary" disabled={action.length < 3 || a.state === "delivered"} onClick={() => run(() => call(`/alerts/${id}/action`, { token, body: { action, unable_to_contact: utc } }))}>Save action</button></div>
      <div className="panel"><h2>3 · Close (human only)</h2>
        {!canClose ? <p className="muted">Your role cannot close clinical alerts. Hand over to the owning clinician.</p> : <>
          <select className="in" value={close.closure_state} onChange={(e) => setClose({ ...close, closure_state: e.target.value })}><option value="">Closure state…</option>{states.map((s) => <option key={s} value={s}>{s.replace(/_/g, " ")}</option>)}</select>
          <textarea className="in" rows={2} style={{ marginTop: 6 }} value={close.outcome} onChange={(e) => setClose({ ...close, outcome: e.target.value })} placeholder="Documented outcome" />
          <label style={{ display: "block", margin: "6px 0" }}><input type="checkbox" checked={close.patient_informed} onChange={(e) => setClose({ ...close, patient_informed: e.target.checked })} /> Patient informed</label>
          <button className="btn danger" disabled={!close.closure_state || close.outcome.length < 5} onClick={() => run(() => call(`/alerts/${id}/close`, { token, body: close }))}>Close alert</button></>}</div>
    </div>}
    <div className="panel"><h2>Escalation and event history</h2>
      <div className="timeline">{(a.history || []).map((h: any, i: number) => <div key={i}><b>{h.type.replace(/_/g, " ")}</b> · {fmt(h.at)} <span className="muted mono">{h.actor || "system"}</span>
        {h.detail && Object.keys(h.detail).length > 0 && <div className="mono muted">{JSON.stringify(h.detail)}</div>}</div>)}</div></div>
  </>);
}

// ----------------------------------------------------------- tasks
function Tasks({ token, openPatient }: any) {
  const { data, error, reload: load } = useLoad<any[]>(() => call("/tasks", { token }), [token]);
  const rows = data || [];
  const [mine, setMine] = useState(true);
  const done = async (t: any) => {
    const outcome = prompt(`Outcome for: ${t.title}`);
    if (!outcome) return;
    try { await call(`/episodes/${t.episode_id}/tasks/${t.id}/complete`, { token, method: "POST", query: { outcome } }); load(); } catch (e: any) { alert(`Not saved: ${e.message}`); }
  };
  const shown = rows.filter((r) => !mine || r.mine);
  return (<>
    <div className="cl-head"><div><h1>Tasks</h1><p>Work items from rules without alerts, pathway activation, withdrawals and identity checks.</p></div>
      <label><input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} /> My role only</label></div>
    {error && <LoadError message={error} retry={load} />}{!error && !data && <Loading className="" />}
    {data && <div className="panel"><table className="t"><thead><tr><th>Task</th><th>Patient</th><th>Source</th><th>Owner</th><th>Created</th><th /></tr></thead>
      <tbody>{shown.map((t) => <tr key={t.id}><td>{t.title}</td><td><a href="#" onClick={(e) => { e.preventDefault(); openPatient(t.episode_id); }}>{t.patient}</a></td>
        <td className="mono">{t.source}</td><td>{t.owner_role}</td><td>{fmt(t.created_at)}</td><td><button className="btn" onClick={() => done(t)}>Complete</button></td></tr>)}
        {!shown.length && <tr><td colSpan={6} className="muted">Nothing open.</td></tr>}</tbody></table></div>}
  </>);
}

// ----------------------------------------------------------- patient record
const PTABS = ["Overview", "Check-ins", "Observations", "Instruments", "Questions", "Discharge", "Medicines", "Tasks"] as const;
function PatientRecord({ token, id, role, openAlert }: any) {
  const { data: tl, error, reload } = useLoad(() => call(`/episodes/${id}`, { token }), [id, token]);
  const [tab, setTab] = useState<(typeof PTABS)[number]>("Overview");
  const [msg, setMsg] = useState("");
  if (error) return <LoadError message={error} retry={reload} />;
  if (!tl) return <Loading className="" />;
  return (<>
    <div className="cl-head"><div><h1>{tl.person.name} <span className="muted mono" style={{ fontSize: 14 }}>{tl.person.mrn}</span></h1>
      <p>{tl.person.age} y · {tl.person.sex} · {tl.diagnosis || "diagnosis not recorded"} {tl.stage ? `· ${tl.stage}` : ""} · {tl.status} · surgery {fmtDate(tl.surgery_date)}{tl.pod !== null ? ` · POD ${tl.pod}` : ""}</p></div>
      <div style={{ textAlign: "right" }} className="muted">Language: {tl.person.language}<br />Channels: {(tl.person.channels || []).join(", ")}</div></div>
    {tl.top_concern && <div className="panel" style={{ borderLeft: "4px solid var(--saffron)" }}><b>Biggest worry:</b> {tl.top_concern}{tl.recovery_goal && <> · <b>Recovery goal:</b> {tl.recovery_goal}</>}</div>}
    {msg && <div className="panel">{msg}</div>}
    <nav className="tabs">{PTABS.map((k) => <button key={k} aria-current={tab === k ? "page" : undefined} onClick={() => setTab(k)}>{k}</button>)}</nav>
    {tab === "Overview" && <Timeline tl={tl} />}
    {tab === "Check-ins" && <CheckIns token={token} id={id} />}
    {tab === "Observations" && <Observations token={token} id={id} setMsg={setMsg} openAlert={openAlert} />}
    {tab === "Instruments" && <Instruments token={token} id={id} setMsg={setMsg} />}
    {tab === "Questions" && <Questions token={token} id={id} role={role} />}
    {tab === "Discharge" && <Discharge token={token} id={id} role={role} />}
    {tab === "Medicines" && <Medicines token={token} id={id} />}
    {tab === "Tasks" && <EpisodeTasks token={token} id={id} />}
  </>);
}

function CheckIns({ token, id }: any) {
  const { data, error, reload } = useLoad<any[]>(() => call(`/episodes/${id}/checkins`, { token }), [id, token]);
  if (error) return <LoadError message={error} retry={reload} />;
  if (!data) return <Loading className="" />;
  if (!data.length) return <div className="panel muted">No check-ins submitted yet. This does not mean the patient is well.</div>;
  return <>{data.map((c) => <div className="panel" key={c.id}><h2>{fmt(c.at)} · {c.channel} · answered by {c.answered_by}</h2>
    <dl className="kv">{c.answers.map((a: any) => <Fragment key={a.key}><dt>{a.label}</dt><dd style={a.key === "redflag" && a.value === "yes" ? { color: "var(--red)", fontWeight: 700 } : {}}>{a.value}</dd></Fragment>)}</dl></div>)}</>;
}

function Timeline({ tl }: any) {
  const prep = tl.preparation;
  return <div className="grid2">
    {prep && <div className="panel"><h2>Preparation</h2><dl className="kv">
      <dt>Monitoring consent</dt><dd>{prep.monitoring_consent ? <span className="chip ok">given</span> : <span className="chip warn">not given – no remote check-ins</span>}</dd>
      <dt>Planned operation</dt><dd>{prep.planned_procedure_recorded ? "recorded" : <span className="chip warn">not recorded</span>}</dd>
      <dt>Lessons read</dt><dd>{prep.lessons.filter((x: any) => x.done).length} of {prep.lessons.length}<br /><span className="muted">{prep.lessons.filter((x: any) => !x.done).map((x: any) => x.topic).join(", ")}</span></dd>
      <dt>Medicines listed</dt><dd>{prep.medicines_listed}</dd></dl></div>}
    {tl.caregivers && <div className="panel"><h2>Caregivers chosen by the patient</h2>
      {tl.caregivers.map((c: any, i: number) => <div key={i} style={{ marginBottom: 6 }}><b>{c.name}</b> ({c.relationship}) <span className={`chip ${c.status === "active" ? "ok" : ""}`}>{c.status}</span><br /><span className="muted">{c.status === "revoked" ? "access removed" : `may see or do: ${c.scopes.join(", ") || "nothing"}`}</span></div>)}
      {!tl.caregivers.length && <p className="muted">None added.</p>}</div>}
    <div className="panel"><h2>Procedures</h2>{tl.procedures.map((p: any) => <div key={p.id} style={{ marginBottom: 8 }}>
      <b>{p.kind}</b> · <span className="mono">{p.codes.join(", ")}</span> · {p.approach || "approach —"}<br />
      <span className="muted">stoma {p.stoma || "—"} · urinary {p.urinary || "—"} · epidural {String(p.epidural ?? "—")} · {fmt(p.end_time || p.created_at)}</span></div>)}
      {!tl.procedures.length && <p className="muted">None recorded.</p>}</div>
    <div className="panel"><h2>Active modules and pathways</h2>
      <p>{tl.families.map((f: string) => <span key={f} className="chip" style={{ marginRight: 4 }}>{f}</span>)}</p>
      {tl.modules.map((m: any) => <div key={m.module} className="mono">{m.module} <span className="muted">– {m.reason}</span></div>)}</div>
    <div className="panel" style={{ gridColumn: "1 / -1" }}><h2>Encounters</h2>
      <div className="timeline">{tl.encounters.map((e: any) => <div key={e.id}><b>{e.type}</b> · {fmt(e.start)}{e.end ? ` → ${fmt(e.end)}` : ""} <span className="muted">{e.reason}</span></div>)}</div>
      {!tl.encounters.length && <p className="muted">No encounters yet.</p>}</div>
  </div>;
}

function Observations({ token, id, setMsg }: any) {
  const [rows, setRows] = useState<any[]>([]);
  const [params, setParams] = useState<any[]>([]);
  const [f, setF] = useState({ param_id: "", value: "", unit: "" });
  const fail = (e: any) => setMsg(`Could not load: ${e.message}`);
  const load = () => call(`/episodes/${id}/observations`, { token }).then(setRows).catch(fail);
  useEffect(() => { load(); call("/registers/P", { token }).then(setParams).catch(fail); }, [id]);
  const pname = (pid: string) => (params.find((p: any) => p[0] === pid) || [])[1] || "";
  const save = async () => {
    setMsg("");
    let v: any = f.value.trim();
    if (v !== "" && !isNaN(Number(v))) v = Number(v); else if (v === "true" || v === "false") v = v === "true"; else { try { v = JSON.parse(v); } catch {} }
    try {
      const r = await call(`/episodes/${id}/observations`, { token, body: { param_id: f.param_id, value: { v }, unit: f.unit || undefined } });
      setMsg(`Saved ${r.param_id}. Rules evaluated: ${Object.values(r.states || {}).filter((x) => x === "fired").length} fired, ${Object.values(r.states || {}).filter((x) => x === "incomplete").length} incomplete (missing data is never treated as normal); ${r.created?.length ?? 0} new alert/task.`);
      setF({ ...f, value: "" }); load();
    } catch (e: any) { setMsg(`Not saved: ${e.message}`); }
  };
  return <>
    <div className="panel"><h2>Record a value (validated against the data dictionary)</h2>
      <div style={{ display: "grid", gridTemplateColumns: "2fr 1fr 100px auto", gap: 8 }}>
        <select className="in" value={f.param_id} onChange={(e) => setF({ ...f, param_id: e.target.value })}><option value="">Parameter…</option>
          {params.map((p: any) => <option key={p[0]} value={p[0]}>{p[0]} · {p[1]}</option>)}</select>
        <input className="in" placeholder="value" value={f.value} onChange={(e) => setF({ ...f, value: e.target.value })} />
        <input className="in" placeholder="unit" value={f.unit} onChange={(e) => setF({ ...f, unit: e.target.value })} />
        <button className="btn primary" disabled={!f.param_id || !f.value} onClick={save}>Save</button></div></div>
    <div className="panel"><table className="t"><thead><tr><th>Parameter</th><th>Value</th><th>Source</th><th>Collected</th><th>Version</th><th /></tr></thead>
      <tbody>{rows.map((o) => <tr key={o.id}><td><span className="mono">{o.param_id}</span> {pname(o.param_id)}</td><td className="mono">{JSON.stringify(o.value?.v)} {o.unit || ""}</td>
        <td>{o.source}{o.verified ? " ✓" : ""}</td><td>{fmt(o.collected_at)}</td><td>v{o.version}</td><td>{o.stale && <span className="chip warn" title={o.stale_note}>stale</span>}</td></tr>)}</tbody></table></div>
  </>;
}

function Instruments({ token, id, setMsg }: any) {
  const [rows, setRows] = useState<any[]>([]);
  const [scr, setScr] = useState("SCR-001");
  const [items, setItems] = useState("{}");
  const load = () => call(`/episodes/${id}/instruments`, { token }).then(setRows).catch((e) => setMsg(`Could not load: ${e.message}`));
  useEffect(() => { load(); }, [id]);
  const save = async () => {
    try { const r = await call(`/episodes/${id}/instruments/${scr}`, { token, body: { items: JSON.parse(items) } }); setMsg(`Scored by server: ${JSON.stringify(r.result ?? r)}`); load(); }
    catch (e: any) { setMsg(`Not scored: ${e.message}`); }
  };
  return <>
    <div className="panel"><h2>Enter instrument items (scored deterministically on the server; missing items are never filled)</h2>
      <div style={{ display: "grid", gridTemplateColumns: "160px 1fr auto", gap: 8 }}>
        <input className="in mono" value={scr} onChange={(e) => setScr(e.target.value)} />
        <input className="in mono" value={items} onChange={(e) => setItems(e.target.value)} placeholder='{"item": value}' />
        <button className="btn primary" onClick={save}>Score</button></div>
      <p className="muted">Item keys per instrument are listed in the API docs (SCR register). Licensed instruments (EORTC) are stored unscored.</p></div>
    <div className="panel"><table className="t"><thead><tr><th>Instrument</th><th>Version</th><th>Total</th><th>Result</th><th>Complete</th><th>When</th></tr></thead>
      <tbody>{rows.map((r) => <tr key={r.id}><td className="mono">{r.scr_id}</td><td>{r.version}</td><td>{r.total ?? "—"}</td><td className="mono">{JSON.stringify(r.result)}</td>
        <td>{r.complete ? "yes" : <span className="chip warn">incomplete</span>}</td><td>{fmt(r.collected_at)}</td></tr>)}</tbody></table></div>
  </>;
}

function Questions({ token, id, role }: any) {
  const { data, error, reload: load } = useLoad<any[]>(() => call(`/episodes/${id}/questions`, { token }), [id, token]);
  const post = async (path: string, body: any) => { try { await call(path, { token, body }); load(); } catch (e: any) { alert(`Not saved: ${e.message}`); } };
  const route = async (q: any) => {
    const assigned_role = prompt("Assign to role (nurse, surgeon, anaesthesiologist, dietitian, physiotherapist, pharmacist)", "nurse");
    if (!assigned_role) return;
    post(`/episodes/${id}/questions/${q.id}/route`, { category: "clinical", assigned_role });
  };
  const answer = async (q: any) => {
    const a = prompt("Answer (plain language)"); if (!a) return;
    post(`/episodes/${id}/questions/${q.id}/answer`, { answer: a });
  };
  if (error) return <LoadError message={error} retry={load} />;
  if (!data) return <Loading className="" />;
  const rows = data;
  return <div className="panel"><table className="t"><thead><tr><th>Kind</th><th>Text</th><th>Urgent</th><th>Status</th><th>Assigned</th><th>Answer</th><th /></tr></thead>
    <tbody>{rows.map((q) => <tr key={q.id}><td>{q.kind}</td><td>{q.text}</td><td>{q.urgent ? "yes" : ""}</td><td>{q.status}</td><td>{q.assigned_role || "—"}</td><td>{q.answer || q.defer_reason || ""}</td>
      <td style={{ whiteSpace: "nowrap" }}>{q.status === "open" && ["coordinator", "nurse"].includes(role) && <button className="btn" onClick={() => route(q)}>Route</button>}{" "}
        {q.status !== "answered" && <button className="btn" onClick={() => answer(q)}>Answer</button>}</td></tr>)}
      {!rows.length && <tr><td colSpan={7} className="muted">No questions.</td></tr>}</tbody></table></div>;
}

function Discharge({ token, id, role }: any) {
  const { data: d, error, reload: load } = useLoad(() => call(`/episodes/${id}/discharge`, { token }), [id, token]);
  const override = async (key: string) => {
    const reason = prompt("Consultant override reason (min 10 characters; audited and reviewed monthly)"); if (!reason) return;
    try { await call(`/episodes/${id}/discharge/override`, { token, body: { item: key, reason } }); load(); } catch (e: any) { alert(e.message); }
  };
  if (error) return <LoadError message={error} retry={load} />;
  if (!d) return <Loading className="" />;
  return <div className="panel"><h2>Discharge readiness (RUL-044 / RUL-045) – {d.ready ? <span className="chip ok">ready</span> : <span className="chip warn">not ready</span>}</h2>
    <p className="muted">PRAANA does not decide fitness for discharge; it shows what is incomplete.</p>
    <table className="t"><thead><tr><th>Item</th><th>Status</th><th>Owner</th><th>Rule</th><th>Detail</th><th /></tr></thead>
      <tbody>{d.items.map((i: any) => <tr key={i.key}><td>{i.label}</td><td>{i.complete ? <span className="chip ok">complete</span> : i.override ? <span className="chip warn">overridden</span> : <span className="chip">incomplete</span>}</td>
        <td>{i.owner}</td><td className="mono">{i.rule}</td><td className="muted">{i.detail}{i.override && ` · override: ${i.override.reason}`}</td>
        <td>{!i.complete && !i.override && role === "surgeon" && <button className="btn" onClick={() => override(i.key)}>Override</button>}</td></tr>)}</tbody></table></div>;
}

function Medicines({ token, id }: any) {
  const { data: m, error, reload } = useLoad<any>(() => call(`/episodes/${id}/medications`, { token }), [id, token]);
  if (error) return <LoadError message={error} retry={reload} />;
  if (!m) return <Loading className="" />;
  const rows = Array.isArray(m) ? m : [...(m.pre_admission || []), ...(m.discharge || [])];
  return <div className="panel"><h2>Medicine lists (display only – PRAANA never prescribes or changes medicines)</h2>
    <table className="t"><thead><tr><th>List</th><th>Medicine</th><th>Dose as written</th><th>Purpose</th><th>Change</th><th>Reason</th></tr></thead>
      <tbody>{rows.map((r: any) => <tr key={r.id}><td>{r.list_type}</td><td>{r.name}</td><td>{r.dose_text}</td><td>{r.purpose_plain}</td><td>{r.change}</td><td>{r.reason}</td></tr>)}
        {!rows.length && <tr><td colSpan={6} className="muted">None recorded.</td></tr>}</tbody></table></div>;
}

function EpisodeTasks({ token, id }: any) {
  const { data: rows, error, reload } = useLoad<any[]>(() => call(`/episodes/${id}/tasks`, { token }), [id, token]);
  if (error) return <LoadError message={error} retry={reload} />;
  if (!rows) return <Loading className="" />;
  return <div className="panel"><table className="t"><thead><tr><th>Task</th><th>Source</th><th>Owner</th><th>Status</th><th>Outcome</th><th>Created</th></tr></thead>
    <tbody>{rows.map((t) => <tr key={t.id}><td>{t.title}</td><td className="mono">{t.source}</td><td>{t.owner_role}</td><td>{t.status}</td><td>{t.outcome}</td><td>{fmt(t.created_at)}</td></tr>)}</tbody></table></div>;
}

// ----------------------------------------------------------- rules governance
function Rules({ token, role }: any) {
  const { data, error, reload: load } = useLoad<any[]>(() => call("/rules", { token }), [token]);
  const rows = data || [];
  const [sel, setSel] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const shown = rows.filter((r) => !filter || `${r.rule_id} ${r.name} ${r.latest_status}`.toLowerCase().includes(filter.toLowerCase()));
  const nActive = rows.filter((r) => r.active_version).length;
  if (sel) return <RuleDetail token={token} id={sel} role={role} back={() => { setSel(null); load(); }} />;
  if (error) return <LoadError message={error} retry={load} />;
  if (!data) return <Loading className="" />;
  return (<>
    <div className="cl-head"><div><h1>Rules library</h1><p>{rows.length} rules · {nActive} active. No rule runs until local values are approved by governance (DRAFT → REVIEWED → APPROVED → ACTIVE).</p></div>
      <input className="in" style={{ width: 240 }} placeholder="Filter…" value={filter} onChange={(e) => setFilter(e.target.value)} /></div>
    <div className="panel"><table className="t"><thead><tr><th>Rule</th><th>Name</th><th>Class</th><th>Implementation</th><th>Latest</th><th>Active</th><th>Missing local values</th></tr></thead>
      <tbody>{shown.map((r) => <tr key={r.rule_id} className="click" onClick={() => setSel(r.rule_id)}><td className="mono">{r.rule_id}</td><td>{r.name}</td><td>{r.evidence_class}</td>
        <td>{r.implementation}</td><td>v{r.latest_version} · {r.latest_status}</td><td>{r.active_version ? <span className="chip ok">v{r.active_version}</span> : <span className="chip">inactive</span>}</td>
        <td className="mono muted">{r.missing_local_values.join(", ")}</td></tr>)}</tbody></table></div>
  </>);
}

function RuleDetail({ token, id, role, back }: any) {
  const [vs, setVs] = useState<any[]>([]);
  const [vals, setVals] = useState<Record<string, string>>({});
  const [note, setNote] = useState("");
  const [appr, setAppr] = useState({ protocol_id: "", effective_date: "" });
  const [err, setErr] = useState("");
  const load = () => call(`/rules/${id}`, { token }).then(setVs);
  const first = () => { setErr(""); load().catch((e) => setErr(e.message)); };
  useEffect(() => { first(); }, [id]);
  const run = async (fn: () => Promise<any>) => { setErr(""); try { await fn(); await load(); } catch (e: any) { setErr(e.message); } };
  if (!vs.length) return err ? <LoadError message={err} retry={first}><button className="btn" onClick={back}>← Library</button></LoadError> : <Loading className="" />;
  const v = vs[vs.length - 1];
  const c = v.definition.card;
  const local = Object.entries(v.parameters).filter(([, p]: any) => p?.local);
  return (<>
    <div className="cl-head"><div><button className="btn" onClick={back}>← Library</button><h1 style={{ marginTop: 10 }}><span className="mono">{id}</span> {c.name}</h1>
      <p>Class {c.cls} · {c.grade} · <span className="mono">{c.refs}</span> {c.locator}</p></div></div>
    {err && <div className="panel error">{err}</div>}
    <div className="grid2">
      <div className="panel"><h2>Blueprint rule card (verbatim)</h2><dl className="kv">
        <dt>Population</dt><dd>{c.pop}</dd><dt>Inputs</dt><dd className="mono">{c.inputs}</dd><dt>Logic</dt><dd>{c.logic}</dd>
        <dt>Action</dt><dd>{c.action}</dd><dt>Owner</dt><dd>{c.owner}</dd><dt>Escalation</dt><dd>{c.esc}</dd><dt>Closure</dt><dd>{c.closure}</dd>
        <dt>Exclusions</dt><dd>{c.excl}</dd><dt>Calculation</dt><dd>{c.calc}</dd></dl></div>
      <div className="panel"><h2>Versions</h2>
        <table className="t"><thead><tr><th>v</th><th>Status</th><th>Reviewed</th><th>Approved</th><th>Protocol</th><th>Effective</th></tr></thead>
          <tbody>{vs.map((x) => <tr key={x.version}><td>{x.version}</td><td>{x.status}</td><td className="mono">{x.reviewed_by?.slice(0, 8) || "—"}</td><td className="mono">{x.approved_by?.slice(0, 8) || "—"}</td><td>{x.protocol || "—"}</td><td>{fmtDate(x.effective_date)}</td></tr>)}</tbody></table>
        <p className="muted">Changing a parameter creates a new DRAFT; the current ACTIVE version keeps running until the new one is activated.</p></div>
    </div>
    <div className="panel"><h2>Local parameters (v{v.version} · {v.status})</h2>
      {local.length === 0 && <p className="muted">No local values required.</p>}
      <table className="t"><tbody>{local.map(([k, p]: any) => <tr key={k}><td className="mono">{k}</td><td>{p.value === null ? <span className="chip warn">not set – rule cannot be approved</span> : <b className="mono">{JSON.stringify(p.value)}</b>}</td>
        <td>{["governance_lead", "surgeon", "anaesthesiologist"].includes(role) && <input className="in" placeholder="local value from approved protocol" value={vals[k] ?? ""} onChange={(e) => setVals({ ...vals, [k]: e.target.value })} />}</td></tr>)}</tbody></table>
      {local.length > 0 && ["governance_lead", "surgeon", "anaesthesiologist"].includes(role) && <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
        <input className="in" placeholder="Change note (source protocol section)" value={note} onChange={(e) => setNote(e.target.value)} />
        <button className="btn" disabled={!note || !Object.values(vals).some(Boolean)} onClick={() => run(() => call(`/rules/${id}/parameters`, { token, body: { note, values: Object.fromEntries(Object.entries(vals).filter(([, x]) => x).map(([k, x]) => [k, isNaN(Number(x)) ? x : Number(x)])) } }))}>Propose values (new DRAFT)</button></div>}
      <p className="muted">Values must come from your institution's approved protocol. PRAANA never supplies clinical thresholds.</p></div>
    <div className="panel"><h2>Lifecycle</h2>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <button className="btn" disabled={v.status !== "DRAFT" || !["governance_lead", "surgeon", "anaesthesiologist"].includes(role)} onClick={() => run(() => call(`/rules/${id}/versions/${v.version}/review`, { token, method: "POST" }))}>Review</button>
        <input className="in" style={{ width: 200 }} placeholder="Protocol ID" value={appr.protocol_id} onChange={(e) => setAppr({ ...appr, protocol_id: e.target.value })} />
        <input className="in" style={{ width: 170 }} type="date" value={appr.effective_date} onChange={(e) => setAppr({ ...appr, effective_date: e.target.value })} />
        <button className="btn" disabled={v.status !== "REVIEWED" || role !== "governance_lead" || !appr.protocol_id || !appr.effective_date} onClick={() => run(() => call(`/rules/${id}/versions/${v.version}/approve`, { token, body: { protocol_id: appr.protocol_id, effective_date: new Date(appr.effective_date).toISOString() } }))}>Approve</button>
        <button className="btn primary" disabled={v.status !== "APPROVED" || role !== "governance_lead"} onClick={() => run(() => call(`/rules/${id}/versions/${v.version}/activate`, { token, method: "POST" }))}>Activate</button>
        <button className="btn danger" disabled={!["ACTIVE", "APPROVED"].includes(v.status) || role !== "governance_lead"} onClick={() => run(() => call(`/rules/${id}/versions/${v.version}/retire`, { token, method: "POST" }))}>Retire</button>
      </div><p className="muted">Reviewer and approver must be different people. Only the governance lead approves and activates.</p></div>
  </>);
}

// ----------------------------------------------------------- governance + audit
function Governance({ token, role }: any) {
  const { data: m, error, reload } = useLoad<any>(() => call("/governance/metrics", { token }), [token]);
  const [esc, setEsc] = useState("");
  if (error) return <LoadError message={error} retry={reload} />;
  if (!m) return <Loading className="" />;
  const Stat = ({ v, l }: any) => <div className="panel"><div className="stat">{v ?? "—"}<small>{l}</small></div></div>;
  return (<>
    <div className="cl-head"><div><h1>Service safety</h1><p>Aggregate only – no patient identifiers.</p></div>
      <button className="btn" onClick={async () => setEsc(`Escalated: ${(await call("/system/escalations/run", { token, method: "POST" })).escalated.length}`)}>Run escalation ladder now</button></div>
    {esc && <div className="panel">{esc}</div>}
    <div className="grid3">
      <Stat v={m.unacknowledged_overdue} l="Unacknowledged & overdue" /><Stat v={m.ever_escalated} l="Alerts ever escalated" />
      <Stat v={m.median_minutes_to_acknowledge?.toFixed?.(1)} l="Median minutes to acknowledge (closed)" />
      <Stat v={m.false_positive_closures} l="False-positive closures" /><Stat v={m.discharge_overrides} l="Discharge overrides" /><Stat v={`${m.patients} / ${m.episodes}`} l="Patients / episodes" />
    </div>
    <div className="grid3">
      <div className="panel"><h2>Open by tier</h2>{Object.entries(m.open_by_tier).map(([k, v]: any) => <div key={k}><Tier t={k} /> {v}</div>)}</div>
      <div className="panel"><h2>Alerts by state</h2>{Object.entries(m.alerts_by_state).map(([k, v]: any) => <div key={k}>{k}: {v}</div>)}</div>
      <div className="panel"><h2>Rule versions by status</h2>{Object.entries(m.rule_versions_by_status).map(([k, v]: any) => <div key={k}>{k}: {v}</div>)}</div>
    </div>
  </>);
}

function Audit({ token }: any) {
  const { data: rows, error, reload } = useLoad<any[]>(() => call("/governance/audit", { token, query: { limit: "300" } }), [token]);
  const [v, setV] = useState<any>(null);
  if (error) return <LoadError message={error} retry={reload} />;
  if (!rows) return <Loading className="" />;
  return (<>
    <div className="cl-head"><div><h1>Audit trail</h1><p>Append-only, hash-chained. Your viewing of this page is itself audited.</p></div>
      <button className="btn" onClick={async () => setV(await call("/governance/audit/verify", { token }))}>Verify hash chain</button></div>
    {v && <div className="panel">{v.valid ? <span className="chip ok">Chain intact</span> : <span className="chip warn">Chain broken</span>} <span className="mono">{JSON.stringify(v)}</span></div>}
    <div className="panel"><table className="t"><thead><tr><th>#</th><th>Time</th><th>Role</th><th>Action</th><th>Object</th><th>Detail</th></tr></thead>
      <tbody>{rows.map((r) => <tr key={r.seq}><td className="mono">{r.seq}</td><td>{fmt(r.ts)}</td><td>{r.actor_role}</td><td>{r.action}</td><td className="mono">{r.object}:{r.object_id?.slice(0, 8)}</td>
        <td className="mono muted" style={{ maxWidth: 380, overflow: "hidden", textOverflow: "ellipsis" }}>{JSON.stringify(r.detail)}</td></tr>)}</tbody></table></div>
  </>);
}
