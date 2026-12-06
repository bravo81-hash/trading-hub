// One crashed screen must not blank the whole hub: the boundary shows what failed and keeps the top bar, the other
// tabs and the drawer working. It clears when resetKey changes (another tab or sub-tab) or on "Try again".
import { Component, ReactNode } from "react";

type Props = { children: ReactNode; where: string; resetKey?: string };
type State = { err: Error | null };

export class ErrorBoundary extends Component<Props, State> {
  state: State = { err: null };

  static getDerivedStateFromError(err: Error): State {
    return { err };
  }

  componentDidUpdate(prev: Props) {
    if (this.state.err && prev.resetKey !== this.props.resetKey) this.setState({ err: null });
  }

  componentDidCatch(err: Error) {
    console.error(`[hub] ${this.props.where} crashed:`, err);
  }

  render() {
    const { err } = this.state;
    if (!err) return this.props.children;
    return (
      <div className="panel" role="alert" style={{ borderColor: "var(--red)" }}>
        <h3 className="dn" style={{ margin: "0 0 6px" }}>This screen failed to draw</h3>
        <p className="muted" style={{ margin: "0 0 8px" }}>{this.props.where}: {err.message || String(err)}. The other tabs still work; the data behind this one is unchanged.</p>
        <button className="btn" onClick={() => this.setState({ err: null })}>Try again</button>
      </div>
    );
  }
}
