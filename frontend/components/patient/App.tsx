"use client";
import type React from "react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { call, fmt, fmtDate, getToken, setToken, IS_DEV, ApiError, queueOffline, flushOffline } from "@/lib/api";
import { t, Lang } from "@/lib/i18n";
import EmergencyScreen from "./Emergency";

type Tab = "today" | "checkin" | "learn" | "ask" | "more";
const ICON: Record<Tab, React.ReactElement> = {
  today: <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 11l9-7 9 7v9a1 1 0 01-1 1h-5v-6H9v6H4a1 1 0 01-1-1z" /></svg>,
  checkin: <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M9 11l3 3 8-8" /><path d="M20 12v7a2 2 0 01-2 2H6a2 2 0 01-2-2V5a2 2 0 012-2h9" /></svg>,
  learn: <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M4 19V5a2 2 0 012-2h13v16H6a2 2 0 00-2 2zm0 0a2 2 0 002 2h13" /></svg>,
  ask: <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 12a8 8 0 01-11.6 7.1L4 21l1.9-5.4A8 8 0 1121 12z" /></svg>,
  more: <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="5" cy="12" r="1.6" /><circle cx="12" cy="12" r="1.6" /><circle cx="19" cy="12" r="1.6" /></svg>,
};

export default function PatientApp() {
  const [token, setTok] = useState<string | null>(null);
  const [me, setMe] = useState<any>(null);
  const [lang, setLang] = useState<Lang>("en");
  const [tab, setTab] = useState<Tab>("today");
  const [sos, setSos] = useState(false);
  const [online, setOnline] = useState(true);
  const [consents, setConsents] = useState<any>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const L = t(lang);

  useEffect(() => { setTok(getToken("patient")); }, []);
  useEffect(() => {
    const up = () => { setOnline(true); flushOffline(token); };
    const down = () => setOnline(false);
    setOnline(navigator.onLine);
    window.addEventListener("online", up); window.addEventListener("offline", down);
    return () => { window.removeEventListener("online", up); window.removeEventListener("offline", down); };
  }, [token]);

  const load = useCallback(async () => {
    if (!token) return;
    setLoadError(null);
    try {
      const m = await call("/me", { token });
      setMe(m);
      if (m.person?.language) setLang(m.person.language);
      if (m.role === "patient" && m.registered) setConsents((await call("/consents", { token })).consents);
      else setConsents({ care_monitoring: { status: "given" } });
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        setToken("patient", null); setTok(null); setMe(null);
      } else {
        setLoadError(e instanceof Error ? e.message : "Unable to load your PRAANA account. Please try again.");
      }
    }
  }, [token]);
  useEffect(() => { load(); }, [load]);

  const episode = me?.episodes?.[0]?.id as string | undefined;
  const signOut = () => { setToken("patient", null); setTok(null); setMe(null); };

  let body: React.ReactElement;
  if (!token) body = <Login L={L} onToken={(tk) => { setToken("patient", tk); setTok(tk); }} />;
  else if (!me && loadError) body = <div className="card"><h3>Unable to connect to PRAANA</h3><p className="note">{loadError}</p><button className="primary" onClick={load}>Retry</button><button className="secondary" onClick={signOut}>Sign in again</button></div>;
  else if (!me) body = <p className="pt-sub">Loading…</p>;
  else if (!me.registered) body = <div className="card"><h3>We could not find your registration</h3><p className="note">Please visit the clinic navigator desk. They will register you with this phone number.</p></div>;
  else if (me.role === "patient" && consents && consents.care_monitoring?.status !== "given") body = <Consent token={token} lang={lang} onDone={load} />;
  else if (!episode) body = <div className="card"><h3>No surgery plan yet</h3><p className="note">Your team will add your plan here.</p></div>;
  else body = (
    <>
      {tab === "today" && <Today token={token} ep={episode} me={me} L={L} go={setTab} />}
      {tab === "checkin" && <CheckIn token={token} ep={episode} L={L} online={online} onEmergency={() => setSos(true)} done={() => setTab("today")} />}
      {tab === "learn" && <Learn token={token} ep={episode} lang={lang} />}
      {tab === "ask" && <Ask token={token} ep={episode} L={L} />}
      {tab === "more" && <More token={token} me={me} lang={lang} setLang={setLang} L={L} signOut={signOut} onEmergency={() => setSos(true)} reload={load} />}
    </>
  );

  return (
    <div className="pt" lang={lang}>
      <div className="pt-frame">
        <header className="pt-top">
          <div className="brand">PRAANA<small>{L.tagline}</small></div>
          <button className="sos" onClick={() => setSos(true)} aria-label={L.emergencyNow}>SOS</button>
        </header>
        <main className="pt-main">
          {lang === "hi" && <div className="banner warn">{L.draftBanner}</div>}
          {!online && <div className="banner warn">{L.offline}</div>}
          {body}
        </main>
        {token && me?.registered && episode && (consents?.care_monitoring?.status === "given") && (
          <nav className="tabbar" aria-label="Main">
            {(["today", "checkin", "learn", "ask", "more"] as Tab[]).map((k) => (
              <button key={k} aria-current={tab === k ? "page" : undefined} onClick={() => setTab(k)}>{ICON[k]}<span>{(L as any)[k]}</span></button>
            ))}
          </nav>
        )}
      </div>
      {sos && <EmergencyScreen onClose={() => setSos(false)} />}
    </div>
  );
}

// ---------------------------------------------------------------- login
function Login({ L, onToken }: { L: any; onToken: (t: string) => void }) {
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [dev, setDev] = useState<string | null>(null);
  const [invite, setInvite] = useState("");
  const [err, setErr] = useState("");
  const send = async () => {
    setErr("");
    try { const r = await call("/auth/otp/request", { body: { phone } }); setSent(true); setDev(r.dev_code || null); } catch (e: any) { setErr(e.message); }
  };
  const verify = async () => {
    setErr("");
    try { const r = await call("/auth/otp/verify", { body: { phone, code, ...(invite ? { as_caregiver_for: invite } : {}) } }); onToken(r.token); } catch (e: any) { setErr(e.message); }
  };
  return (
    <div>
      <h1 className="pt-h1">{L.welcome}</h1>
      <p className="pt-sub">{L.notEmergency}</p>
      <label className="label" htmlFor="ph">{L.phone}</label>
      <input id="ph" className="field" inputMode="tel" autoComplete="tel" value={phone} onChange={(e) => setPhone(e.target.value.replace(/[^0-9+]/g, ""))} placeholder="98XXXXXXXX" />
      {!sent ? <button className="big primary" style={{ marginTop: 14 }} disabled={phone.length < 10} onClick={send}>{L.sendCode}</button> : (
        <>
          <label className="label" htmlFor="otp">{L.code}</label>
          <input id="otp" className="field" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} />
          {IS_DEV && dev && <p className="dev" style={{ marginTop: 8 }}>Development only – synthetic code: <b>{dev}</b></p>}
          <details style={{ margin: "12px 0" }}><summary className="note">I am a caregiver with an invitation</summary>
            <input className="field" style={{ marginTop: 8, fontSize: 14 }} value={invite} onChange={(e) => setInvite(e.target.value.trim())} placeholder="Invitation code" /></details>
          <button className="big primary" disabled={code.length !== 6} onClick={verify}>{L.verify}</button>
        </>
      )}
      {err && <p className="error" role="alert">{err}</p>}
      {IS_DEV && <p className="note" style={{ marginTop: 20 }}>Synthetic demo patients: 9990000001 (home, stoma), 9990000002 (preparing), 9990000003 (post-op).</p>}
    </div>
  );
}

// ---------------------------------------------------------------- consent (layered notice, separate purposes)
function Consent({ token, lang, onDone }: { token: string; lang: Lang; onDone: () => void }) {
  const [n, setN] = useState<any>(null);
  const [d, setD] = useState<Record<string, boolean>>({});
  const [more, setMore] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => { call(`/notice/${lang}`).then(setN); }, [lang]);
  if (!n) return <p className="pt-sub">Loading…</p>;
  const save = async () => {
    try { await call("/consents", { token, body: { decisions: Object.fromEntries(Object.keys(n.purposes).map((k) => [k, !!d[k]])), notice_version: n.version, language: lang } }); onDone(); }
    catch (e: any) { setErr(e.message); }
  };
  return (
    <div>
      <h1 className="pt-h1">Before we start</h1>
      {n.fallback && <div className="banner warn">This notice is shown in English because the {lang === "hi" ? "Hindi" : ""} version has not yet been validated.</div>}
      {n.validation_status === "draft" && <div className="banner warn">Draft notice – awaiting legal and data-protection review.</div>}
      <div className="card"><p style={{ fontSize: 17, lineHeight: 1.5, margin: 0 }}>{n.summary}</p>
        <button className="btn" style={{ marginTop: 10 }} onClick={() => setMore(!more)}>{more ? "Show less" : "Read the full notice"}</button>
        {more && <p className="note" style={{ marginTop: 10 }}>{n.detail}</p>}
      </div>
      <div className="card">
        <h3>Choose each one separately</h3>
        {Object.entries(n.purposes).map(([k, label]: any) => (
          <label key={k} className="toggle"><span>{label}{k === "care_monitoring" && <><br /><span className="note">Needed for check-ins and messages. Saying no does not change your hospital care.</span></>}</span>
            <input type="checkbox" checked={!!d[k]} onChange={(e) => setD({ ...d, [k]: e.target.checked })} /></label>
        ))}
      </div>
      <button className="big primary" onClick={save}>Save my choices</button>
      <p className="note" style={{ marginTop: 10 }}>You can change these at any time under More → Your choices.</p>
      {err && <p className="error">{err}</p>}
    </div>
  );
}

// ---------------------------------------------------------------- today
function Today({ token, ep, me, L, go }: any) {
  const [v, setV] = useState<any>(null);
  const [next, setNext] = useState<any>(null);
  const [asked, setAsked] = useState(false);
  useEffect(() => {
    call(`/episodes/${ep}/patient-view`, { token }).then(setV).catch(() => {});
    call(`/episodes/${ep}/next-steps`, { token }).then(setNext).catch(() => {});
  }, [ep, token]);
  if (!v) return <p className="pt-sub">Loading…</p>;
  const phases = ["PREPARE", "RECOVER", "RECONNECT"];
  const idx = phases.indexOf(v.phase);
  const requestCall = async () => { await call(`/episodes/${ep}/questions`, { token, body: { text: "Please call me", urgent: true } }); setAsked(true); };
  return (
    <div>
      <span className="phase">{v.phase} · {L.phase[v.phase]}</span>
      <div className="journey" aria-hidden>{phases.map((p, i) => <div key={p} className={i < idx ? "on" : i === idx ? "cur" : ""} />)}</div>
      <h1 className="pt-h1">Namaste{me.person?.name ? `, ${me.person.name.split(" ")[0]}` : ""}</h1>
      <p className="pt-sub">{v.status === "preop" ? `Your operation is planned for ${fmtDate(v.surgery_date)}.` : v.pod !== null && v.pod >= 0 ? `Day ${v.pod} after your operation.` : ""}</p>
      {v.reports_with_team.length > 0 && <div className="banner warn"><b>Your report is with the care team.</b> They will contact you. If you feel worse, use SOS.</div>}
      {v.status !== "preop" || true ? (v.checkin_done_today
        ? <div className="banner ok">✓ {L.checkinDone}</div>
        : <button className="big primary" onClick={() => go("checkin")} style={{ marginBottom: 14 }}>{L.startCheckin} · ~1 min</button>) : null}
      <div className="card">
        <h3>{L.worry}</h3>
        <p className="note">{v.top_concern ? `“${v.top_concern}”` : "Tell us in your own words. A named person will answer."}</p>
        <button className="btn" onClick={() => go("ask")}>{v.top_concern ? "See my questions" : "Tell us"}</button>
        {v.open_questions > 0 && <span className="chip warn" style={{ marginLeft: 8 }}>{v.open_questions} open</span>}
      </div>
      {next && (next.appointments.length > 0 || next.pending.length > 0) && <div className="card"><h3>My next steps</h3>
        {next.appointments.map((a: any) => <div className="list-row" key={a.id}><span>{a.purpose}<br /><span className="note">{a.place}</span></span><b>{fmt(a.when)}</b></div>)}
        {next.pending.map((p: any, i: number) => <div className="list-row" key={i}><span>{p.item}<br /><span className="note">Owner: {p.owner_role}</span></span><span className={`chip ${p.communicated ? "ok" : ""}`}>{p.communicated ? "Discussed" : `Due ${fmtDate(p.due_at)}`}</span></div>)}
      </div>}
      <button className="big secondary" onClick={requestCall} disabled={asked}>{asked ? "Call requested ✓" : L.callTeam}</button>
      <p className="note" style={{ marginTop: 12 }}>{L.notEmergency}</p>
    </div>
  );
}

// ---------------------------------------------------------------- adaptive check-in (one question per screen)
function CheckIn({ token, ep, L, online, onEmergency, done }: any) {
  const [items, setItems] = useState<any[] | null>(null);
  const [a, setA] = useState<Record<string, any>>({});
  const [i, setI] = useState(0);
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState("");
  const clientId = useMemo(() => `ck-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`, []);
  useEffect(() => { call(`/episodes/${ep}/checkin`, { token }).then((r) => setItems(r.items)).catch((e) => setErr(e.message)); }, [ep, token]);
  if (err) return <div className="banner danger">{err}</div>;
  if (!items) return <p className="pt-sub">Loading…</p>;
  // show_if: every key must match; a multi-select answer matches if it contains any listed value
  const matches = (ans: any, vals: any[]) => (Array.isArray(ans) ? ans.some((x) => vals.includes(x)) : vals.includes(ans));
  const visible = items.filter((q) => !q.show_if || Object.entries(q.show_if).every(([k, vals]: any) => matches(a[k], vals)));
  const q = visible[i];
  const submit = async (answers: Record<string, any>) => {
    const body = { answers, channel: "app", client_id: clientId };
    if (!online) { queueOffline({ path: `/episodes/${ep}/checkin`, body }); setRes({ offline: true }); return; }
    try { setRes(await call(`/episodes/${ep}/checkin`, { token, body })); } catch (e: any) { queueOffline({ path: `/episodes/${ep}/checkin`, body }); setRes({ offline: true, error: e.message }); }
  };
  const choose = (v: any) => {
    const na = { ...a, [q.id]: v };
    setA(na);
    if (q.kind === "redflag" && v === "yes") { onEmergency(); submit(na); return; }  // emergency first, never wait for the server
    if (q.kind !== "multi") setTimeout(() => setI((x) => x + 1), 120);
  };
  if (res) return (
    <div>
      <h1 className="pt-h1">{res.emergency ? "Please get help now" : "Thank you"}</h1>
      {res.offline && <div className="banner warn">{L.offline}</div>}
      {res.next_step && <div className={`banner ${res.emergency || res.patient_instructions?.some((p: any) => ["RED", "AMBER"].includes(p.tier)) ? "danger" : "ok"}`}>{res.next_step}</div>}
      {res.patient_instructions?.map((p: any, k: number) => <div key={k} className="card"><p style={{ margin: 0, fontSize: 17 }}>{p.message}</p></div>)}
      <button className="big primary" onClick={done}>Done</button>
    </div>
  );
  if (!q) return (
    <div><h1 className="pt-h1">Ready to send</h1><p className="pt-sub">{Object.keys(a).length} answers.</p>
      <label className="label" htmlFor="need">Is there one thing you need help with? (optional)</label>
      <textarea id="need" className="field" style={{ minHeight: 80, marginBottom: 12 }} value={a.need ?? ""} onChange={(e) => setA({ ...a, need: e.target.value })} />
      <button className="big primary" onClick={() => submit(a)}>{L.submit}</button>
      <button className="big secondary" style={{ marginTop: 10 }} onClick={() => setI(Math.max(0, i - 1))}>{L.back}</button></div>
  );
  return (
    <div>
      <div className="progress" aria-label={`Question ${i + 1} of ${visible.length}`}><span style={{ width: `${(i / visible.length) * 100}%` }} /></div>
      <p className="qtext">{q.text}</p>
      {q.why && <p className="why">{q.why}</p>}
      {q.kind === "scale" && <div className="scale">{q.options.map((o: any) => <button key={o.v} aria-pressed={a[q.id] === o.v} onClick={() => choose(o.v)}>{o.label}</button>)}</div>}
      {(q.kind === "choice" || q.kind === "redflag") && q.options.map((o: any) => (
        <button key={String(o.v)} className="opt" aria-pressed={a[q.id] === o.v} onClick={() => choose(o.v)}><span className="dot" />{o.label}</button>))}
      {q.kind === "multi" && <>{q.options.map((o: any) => {
        const cur: any[] = a[q.id] || [];
        const on = cur.includes(o.v);
        const pick = () => {
          const nv = o.v === "none" ? ["none"] : on ? cur.filter((x) => x !== o.v) : [...cur.filter((x) => x !== "none"), o.v];
          setA({ ...a, [q.id]: nv });
          if (o.v === "none") setTimeout(() => setI((x) => x + 1), 120);  // "None of these" moves on – one tap
        };
        return <button key={o.v} className="opt" aria-pressed={on} onClick={pick}><span className="dot" />{o.label}</button>;
      })}<button className="big primary" onClick={() => setI(i + 1)}>{L.next}</button></>}
      {q.kind === "number" && <><input className="field" inputMode="numeric" value={a[q.id] ?? ""} onChange={(e) => setA({ ...a, [q.id]: e.target.value.replace(/\D/g, "") })} placeholder="mL" />
        <button className="big primary" style={{ marginTop: 12 }} onClick={() => setI(i + 1)}>{L.next}</button></>}
      {q.kind === "text" && <><textarea className="field" value={a[q.id] ?? ""} onChange={(e) => setA({ ...a, [q.id]: e.target.value })} />
        <button className="big primary" style={{ marginTop: 12 }} onClick={() => setI(i + 1)}>{L.next}</button></>}
      <div style={{ display: "flex", justifyContent: "space-between", marginTop: 14 }}>
        <button className="btn" disabled={i === 0} onClick={() => setI(i - 1)}>{L.back}</button>
        {q.kind !== "redflag" && <button className="btn" onClick={() => setI(i + 1)}>{L.skip}</button>}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- learn
function Learn({ token, ep, lang }: any) {
  const [items, setItems] = useState<any[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const load = () => call(`/episodes/${ep}/education`, { token, query: { lang } }).then(setItems);
  useEffect(() => { load(); }, [ep, lang]);
  const complete = async (id: string) => { await call(`/episodes/${ep}/education/${id}/complete`, { token, method: "POST" }); load(); };
  return (
    <div>
      <h1 className="pt-h1">Learn</h1>
      {items.some((x) => x.status === "draft") && <div className="banner warn">These lessons are drafts awaiting approval by your clinical team. Follow your team's advice if anything differs.</div>}
      {items[0]?.language_note && <div className="banner warn">{items[0].language_note}</div>}
      {items.map((x) => (
        <div className="card" key={x.edu_id}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}><h3>{x.topic}</h3>{x.completed && <span className="chip ok">Done</span>}</div>
          <p className="note">{x.phase} · {x.audience}</p>
          {open === x.edu_id ? <><p style={{ fontSize: 17, lineHeight: 1.5 }}>{x.body}</p>
            {x.teach_back && <p className="note"><b>Think about:</b> {x.teach_back}</p>}
            {!x.completed && <button className="btn" onClick={() => complete(x.edu_id)}>I have read this</button>}</> :
            <button className="btn" onClick={() => setOpen(x.edu_id)}>Open</button>}
        </div>))}
    </div>
  );
}

// ---------------------------------------------------------------- ask
function Ask({ token, ep, L }: any) {
  const [qs, setQs] = useState<any[]>([]);
  const [text, setText] = useState("");
  const [urgent, setUrgent] = useState(false);
  const [kind, setKind] = useState<"question" | "top_concern">("question");
  const load = () => call(`/episodes/${ep}/questions`, { token }).then(setQs);
  useEffect(() => { load(); }, [ep]);
  const send = async () => { await call(`/episodes/${ep}/questions`, { token, body: { text, urgent, kind } }); setText(""); setUrgent(false); load(); };
  return (
    <div>
      <h1 className="pt-h1">{L.ask_q}</h1>
      <div className="card">
        <div style={{ display: "flex", gap: 8, marginBottom: 10 }}>
          <button className="btn" aria-pressed={kind === "question"} style={kind === "question" ? { background: "var(--teal-soft)" } : {}} onClick={() => setKind("question")}>Question</button>
          <button className="btn" aria-pressed={kind === "top_concern"} style={kind === "top_concern" ? { background: "var(--teal-soft)" } : {}} onClick={() => setKind("top_concern")}>My biggest worry</button>
        </div>
        <textarea className="field" aria-label="Your question" value={text} onChange={(e) => setText(e.target.value)} placeholder={kind === "top_concern" ? L.worry : "Type your question"} />
        <label className="toggle"><span>{L.urgent}</span><input type="checkbox" checked={urgent} onChange={(e) => setUrgent(e.target.checked)} /></label>
        <button className="big primary" disabled={!text.trim()} onClick={send}>{L.submit}</button>
      </div>
      <h3>{L.myQuestions}</h3>
      {qs.map((q) => (
        <div className="card" key={q.id}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}><b>{q.kind === "top_concern" ? "Worry" : "Question"}</b>
            <span className={`chip ${q.status === "answered" ? "ok" : "warn"}`}>{q.status === "answered" ? L.answered : q.status === "deferred" ? "Deferred" : `${L.withTeam}${q.assigned_role ? ` · ${q.assigned_role}` : ""}`}</span></div>
          <p style={{ margin: "8px 0" }}>“{q.text}”</p>
          {q.answer && <p className="banner ok" style={{ margin: 0 }}>{q.answer}</p>}
          {q.defer_reason && <p className="note">{q.defer_reason}</p>}
        </div>))}
    </div>
  );
}

// ---------------------------------------------------------------- more: language, consents, caregivers, privacy
function More({ token, me, lang, setLang, L, signOut, onEmergency, reload }: any) {
  const [view, setView] = useState<"menu" | "consent" | "care" | "privacy">("menu");
  const savePrefs = async (l: Lang) => { setLang(l); if (me.role === "patient") await call("/me/preferences", { token, method: "PATCH", body: { language: l } }); };
  if (view === "consent") return <MyConsents token={token} back={() => setView("menu")} />;
  if (view === "care") return <Caregivers token={token} back={() => setView("menu")} />;
  if (view === "privacy") return <Privacy token={token} back={() => setView("menu")} />;
  return (
    <div>
      <h1 className="pt-h1">{L.more}</h1>
      <div className="card"><h3>{L.language}</h3>
        <div style={{ display: "flex", gap: 10 }}>
          <button className={`big ${lang === "en" ? "primary" : "secondary"}`} onClick={() => savePrefs("en")}>English</button>
          <button className={`big ${lang === "hi" ? "primary" : "secondary"}`} onClick={() => savePrefs("hi")}>हिंदी</button>
        </div>
        <p className="note">Hindi screens are a draft awaiting language validation.</p>
      </div>
      {me.role === "patient" && <>
        <button className="opt" onClick={() => setView("consent")}>{L.consent}</button>
        <button className="opt" onClick={() => setView("care")}>{L.caregivers}</button>
        <button className="opt" onClick={() => setView("privacy")}>{L.privacy}</button>
      </>}
      {me.role === "caregiver" && <div className="banner warn">You are signed in as a caregiver. You see only what {me.person?.name} has allowed: {me.scopes?.join(", ")}. You are a partner in care, not a replacement for the clinical team.</div>}
      <button className="opt" onClick={onEmergency}>{L.emergency}</button>
      <button className="big secondary" onClick={signOut} style={{ marginTop: 10 }}>{L.signout}</button>
    </div>
  );
}

function MyConsents({ token, back }: any) {
  const [c, setC] = useState<any>({});
  const [msg, setMsg] = useState("");
  const load = () => call("/consents", { token }).then((r) => setC(r.consents));
  useEffect(() => { load(); }, []);
  const withdraw = async (p: string) => { const r = await call(`/consents/${p}/withdraw`, { token, method: "POST" }); setMsg(r.message || "Withdrawn."); load(); };
  return (
    <div><button className="btn" onClick={back}>← Back</button><h1 className="pt-h1">Your choices</h1>
      {msg && <div className="banner ok">{msg}</div>}
      {Object.entries(c).map(([k, v]: any) => (
        <div className="card" key={k}><b>{k.replace(/_/g, " ")}</b><p className="note">{v.status} · {fmt(v.at)} · {v.given_by}</p>
          {v.status === "given" && !k.startsWith("caregiver:") && <button className="btn" onClick={() => withdraw(k)}>Withdraw</button>}</div>))}
    </div>
  );
}

const SCOPE_LABEL: Record<string, string> = { reminders: "Reminders", plan: "My plan", medicines: "My medicines", symptoms: "Report symptoms for me", results: "Test results", messages: "Messages with the team" };
function Caregivers({ token, back }: any) {
  const [rows, setRows] = useState<any[]>([]);
  const [f, setF] = useState({ name: "", relationship: "", phone: "" });
  const [scopes, setScopes] = useState<string[]>(["reminders"]);
  const [last, setLast] = useState<any>(null);
  const load = () => call("/caregivers", { token }).then(setRows);
  useEffect(() => { load(); }, []);
  const invite = async () => { setLast(await call("/caregivers", { token, body: { ...f, scopes } })); setF({ name: "", relationship: "", phone: "" }); load(); };
  const revoke = async (id: string) => { await call(`/caregivers/${id}/revoke`, { token, method: "POST" }); load(); };
  return (
    <div><button className="btn" onClick={back}>← Back</button><h1 className="pt-h1">Who can help me</h1>
      {rows.map((r) => <div className="card" key={r.id}><b>{r.name}</b> <span className="note">({r.relationship})</span>
        <p className="note">{r.scopes.map((s: string) => SCOPE_LABEL[s]).join(" · ")}</p>
        <span className={`chip ${r.status === "active" ? "ok" : r.status === "revoked" ? "" : "warn"}`}>{r.status}</span>
        {r.status !== "revoked" && <button className="btn" style={{ marginLeft: 10 }} onClick={() => revoke(r.id)}>Remove access</button>}</div>)}
      <div className="card"><h3>Invite someone</h3>
        <input className="field" style={{ fontSize: 16, marginBottom: 8 }} placeholder="Name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
        <input className="field" style={{ fontSize: 16, marginBottom: 8 }} placeholder="Relationship" value={f.relationship} onChange={(e) => setF({ ...f, relationship: e.target.value })} />
        <input className="field" style={{ fontSize: 16 }} placeholder="Their mobile" inputMode="tel" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} />
        <p className="label">What may they see or do?</p>
        {Object.entries(SCOPE_LABEL).map(([k, v]) => <label className="toggle" key={k}><span>{v}{k === "results" && <span className="note"> – off unless you choose</span>}</span>
          <input type="checkbox" checked={scopes.includes(k)} onChange={(e) => setScopes(e.target.checked ? [...scopes, k] : scopes.filter((s) => s !== k))} /></label>)}
        <button className="big primary" disabled={!f.name || f.phone.length < 10} onClick={invite}>Send invitation</button>
        {last && <p className="banner ok" style={{ marginTop: 10 }}>Invitation code for {f.name || "your caregiver"}: <b className="mono">{last.id}</b></p>}
      </div>
    </div>
  );
}

function Privacy({ token, back }: any) {
  const [s, setS] = useState<any>(null);
  const [type, setType] = useState("access");
  const [detail, setDetail] = useState("");
  const [msg, setMsg] = useState("");
  useEffect(() => { call("/me/data-summary", { token }).then(setS); }, []);
  const send = async () => { const r = await call("/rights-requests", { token, body: { type, detail } }); setMsg(r.note || "Request received. The data-protection officer will reply."); setDetail(""); };
  return (
    <div><button className="btn" onClick={back}>← Back</button><h1 className="pt-h1">Privacy</h1>
      {s && <div className="card"><h3>What PRAANA holds about you</h3>
        <p className="note">{s.observations} health entries · {s.episodes} care episode(s)</p>
        <h3 style={{ marginTop: 10 }}>Recently viewed by</h3>
        {s.recent_access.slice(0, 8).map((r: any, i: number) => <div className="list-row" key={i}><span>{r.role} · {r.what}</span><span className="note">{fmt(r.when)}</span></div>)}</div>}
      <div className="card"><h3>Make a request</h3>
        <select className="field" style={{ fontSize: 16 }} value={type} onChange={(e) => setType(e.target.value)}>
          <option value="access">See my information</option><option value="correction">Correct my information</option><option value="erasure">Delete my information</option>
          <option value="grievance">Complaint</option><option value="nomination">Nominate someone to act for me</option></select>
        <textarea className="field" style={{ marginTop: 8 }} value={detail} onChange={(e) => setDetail(e.target.value)} placeholder="Tell us more" />
        <button className="big primary" disabled={detail.length < 3} onClick={send}>Send request</button>
        {msg && <p className="banner ok" style={{ marginTop: 10 }}>{msg}</p>}</div>
    </div>
  );
}
