import { useHub } from "../../shell/context";

// Chunk C10. The frame and banner are fixed now so the amber "staging" look never drifts.
export default function StageTab() {
  const { shell } = useHub();
  return (
    <div className="stage-page">
      <p><b style={{ color: "var(--amber)" }}>ORDER STAGING: nothing transmits.</b> Orders are created in TWS with transmit off; you send them from TWS.</p>
      {!shell?.staging_enabled && <p className="muted" style={{ marginTop: 8 }}>Staging is switched off until cutover.</p>}
    </div>
  );
}
