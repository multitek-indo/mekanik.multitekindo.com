# Testing v0.1.0

Run `npm test` on Node.js 22+. Tests cover Ohm, marking SMD, capacitor, filter, HTTPS URL, repair message and HTTP allowlist.

Manual QA (not yet verified):
- Desktop and 390px mobile: no horizontal scrolling, navigation and labels readable.
- Search JUKI, filter brand and type; unknown search shows empty state.
- Ohm 24 V / 0.5 A -> 48 Ω / 12 W.
- SMD 103 -> 10 kΩ; 4R7 -> 4.7 Ω.
- 100 nF -> 100000 pF / 0.1 µF.
- Repair form: fill model and symptom, generate WhatsApp link; changing data invalidates old link. Do not send test messages to production contact.
- Verify official links, public document rights and approved contact before launch.
