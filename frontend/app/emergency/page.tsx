"use client";
import EmergencyScreen from "@/components/patient/Emergency";
export default function Page() { return <EmergencyScreen onClose={() => history.length > 1 ? history.back() : (location.href = "/")} />; }
