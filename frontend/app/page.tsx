import Link from "next/link";
export default function Home() {
  return (
    <main className="pt"><div className="pt-frame" style={{ padding: 24 }}>
      <div className="brand" style={{ fontSize: 30, marginTop: 30 }}>PRAANA<small>PREPARE → RECOVER → RECONNECT</small></div>
      <p className="pt-sub" style={{ marginTop: 18 }}>A companion for people having cancer surgery, connected to their hospital team.</p>
      <div className="banner warn">Working build for testing with <b>synthetic data only</b>. Not approved for clinical use.</div>
      <Link href="/patient/" className="big primary" style={{ textDecoration: "none", marginBottom: 12 }}>I am a patient or caregiver</Link>
      <Link href="/clinician/" className="big secondary" style={{ textDecoration: "none", marginBottom: 12 }}>Hospital staff sign-in</Link>
      <Link href="/emergency/" className="big" style={{ textDecoration: "none", background: "#b42318", color: "#fff" }}>Emergency information</Link>
    </div></main>
  );
}
