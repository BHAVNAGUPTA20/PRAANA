// UI strings. Hindi strings are DRAFT and must be validated by the clinical language panel before patient use (EDU / REL-003).
// Clinical education content is served from the API and is NOT translated here.
export type Lang = "en" | "hi";
export const HI_STATUS = "draft-unvalidated";

const S = {
  en: {
    tagline: "PREPARE → RECOVER → RECONNECT",
    welcome: "Your companion for surgery and recovery",
    phone: "Your mobile number", sendCode: "Send code", code: "6-digit code", verify: "Continue",
    today: "Today", checkin: "Check-in", learn: "Learn", ask: "Ask", more: "More",
    emergency: "Emergency", emergencyNow: "Emergency help",
    callTeam: "Request a call", notEmergency: "PRAANA is not an emergency service.",
    startCheckin: "Start today's check-in", checkinDone: "Today's check-in is done – thank you",
    next: "Next", back: "Back", submit: "Send", skip: "Skip",
    worry: "What worries you most?", ask_q: "Ask your team a question", urgent: "I need an answer before my next visit",
    myQuestions: "My questions", withTeam: "With the team", answered: "Answered",
    consent: "Your choices", privacy: "Privacy", caregivers: "Who can help me", language: "Language",
    signout: "Sign out", phase: { PREPARE: "Preparing for surgery", RECOVER: "Recovering", RECONNECT: "Reconnecting" },
    offline: "You are offline. Your answers will be sent when you are back online.",
    draftBanner: "",
  },
  hi: {
    tagline: "तैयारी → स्वास्थ्य लाभ → फिर से जुड़ना",
    welcome: "सर्जरी और रिकवरी में आपका साथी",
    phone: "आपका मोबाइल नंबर", sendCode: "कोड भेजें", code: "6 अंकों का कोड", verify: "आगे बढ़ें",
    today: "आज", checkin: "जाँच", learn: "जानें", ask: "पूछें", more: "और",
    emergency: "आपातकाल", emergencyNow: "आपातकालीन सहायता",
    callTeam: "कॉल का अनुरोध करें", notEmergency: "PRAANA आपातकालीन सेवा नहीं है।",
    startCheckin: "आज की जाँच शुरू करें", checkinDone: "आज की जाँच पूरी हो गई – धन्यवाद",
    next: "आगे", back: "पीछे", submit: "भेजें", skip: "छोड़ें",
    worry: "आपको सबसे ज़्यादा किस बात की चिंता है?", ask_q: "अपनी टीम से प्रश्न पूछें", urgent: "मुझे अगली मुलाकात से पहले उत्तर चाहिए",
    myQuestions: "मेरे प्रश्न", withTeam: "टीम के पास", answered: "उत्तर दिया गया",
    consent: "आपकी पसंद", privacy: "गोपनीयता", caregivers: "कौन मेरी मदद कर सकता है", language: "भाषा",
    signout: "साइन आउट", phase: { PREPARE: "सर्जरी की तैयारी", RECOVER: "स्वास्थ्य लाभ", RECONNECT: "फिर से जुड़ना" },
    offline: "आप ऑफ़लाइन हैं। ऑनलाइन होने पर आपके उत्तर भेज दिए जाएँगे।",
    draftBanner: "हिंदी अनुवाद अभी सत्यापित नहीं है (ड्राफ़्ट)। चिकित्सा जानकारी अंग्रेज़ी में दिखाई जा रही है।",
  },
};
export function t(lang: Lang) { return S[lang]; }
