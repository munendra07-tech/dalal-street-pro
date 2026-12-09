// Shown on every screen that displays model output (AI prediction, AI screener,
// research assistant). Keep the wording in one place so it stays consistent.
export const RESEARCH_NOTICE =
  "Research demo, not investment advice. These are outputs of experimental models " +
  "on demo data, not recommendations to buy or sell. Past patterns do not predict future returns.";

export default function ResearchNotice({ style }) {
  return (
    <div
      role="note"
      style={{
        border: "1px solid #b45309",
        background: "rgba(180, 83, 9, 0.12)",
        color: "#fde68a",
        borderRadius: 8,
        padding: "8px 12px",
        fontSize: 12,
        lineHeight: 1.5,
        marginBottom: 12,
        ...style,
      }}
    >
      <strong>Research demo · Not advice.</strong> {RESEARCH_NOTICE.replace("Research demo, not investment advice. ", "")}
    </div>
  );
}
