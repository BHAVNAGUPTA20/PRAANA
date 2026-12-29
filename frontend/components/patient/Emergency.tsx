"use client";
import { useEffect, useState } from "react";
import { API } from "@/lib/api";

// Built-in copy so the card works with no network and no login (TST-064). Server version replaces it when reachable.
const FALLBACK = {
  emergency_number: "112",
  hospital_emergency_phone: "[set hospital emergency number]",
  service_hours: "Messages are reviewed only during the hours your hospital sets.",
  emergency_signs: ["Severe or sudden breathlessness", "Chest pain", "Fainting or collapse", "Heavy bleeding", "New confusion or very drowsy", "Stoma turning dark purple or black"],
  urgent_signs: ["Cannot keep fluids down / repeated vomiting", "Swelling of the tummy with pain", "Not passing urine", "Wound with pus or opening", "Fever with feeling worse", "One leg swollen or painful"],
  instruction: "If you have an emergency sign, call 112 or go to the nearest emergency department now. Do not wait for a reply from the app.",
  content_status: "DRAFT – pending clinical governance approval (EDU-015)",
};

export function useEmergencyCard() {
  const [card, setCard] = useState(FALLBACK);
  const [offline, setOffline] = useState(false);
  useEffect(() => {
    fetch(`${API}/public/emergency`).then((r) => { if (!r.ok) throw new Error(String(r.status)); return r.json(); }).then((j) => { setCard(j); setOffline(false); }).catch(() => setOffline(true));
  }, []);
  return { card, offline };
}

export default function EmergencyScreen({ onClose }: { onClose?: () => void }) {
  const { card, offline } = useEmergencyCard();
  return (
    <div className="emergency-screen" role="alertdialog" aria-labelledby="em-title">
      <div style={{ fontWeight: 800, letterSpacing: ".12em" }}>PRAANA · EMERGENCY</div>
      <h1 id="em-title">This may be serious.</h1>
      <p style={{ fontSize: 19, lineHeight: 1.45 }}>{card.instruction}</p>
      <a className="call" href={`tel:${card.emergency_number}`}>Call {card.emergency_number}</a>
      <p style={{ fontSize: 15 }}>Hospital emergency: <b>{card.hospital_emergency_phone}</b></p>
      <h2 style={{ fontSize: 18, marginBottom: 0 }}>Emergency signs</h2>
      <ul>{card.emergency_signs.map((s) => <li key={s}>{s}</li>)}</ul>
      <h2 style={{ fontSize: 18, marginBottom: 0 }}>Contact the team today if</h2>
      <ul>{card.urgent_signs.map((s) => <li key={s}>{s}</li>)}</ul>
      <p style={{ fontSize: 13, opacity: .85 }}>{card.service_hours}<br />{offline ? "Shown from this device (offline)." : ""} {card.content_status}</p>
      {onClose && <button onClick={onClose}>Close</button>}
    </div>
  );
}
