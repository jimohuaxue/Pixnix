import type { Block, Mark } from "./core";
import { Text } from "./Text";

// Extracted tables are stored as searchable text. Keep the original offsets
// so highlights still point to the same characters after a layout change.
export function splitTable(block: Block) {
  if (block.kind !== "text" || !block.en.includes(" | ")) return;
  const start = block.en.lastIndexOf("\n\n");
  const body = start < 0 ? block.en : block.en.slice(start + 2);
  if (start >= 0 && !/^Table\./i.test(block.id)) return;
  const rows = body.split("\n").map((row) => row.split(" | "));
  if (
    rows.length < 2 ||
    rows[0].length < 2 ||
    rows.some((row) => row.length !== rows[0].length)
  )
    return;
  const shared = block.zh.endsWith("\n\n" + body);
  return {
    rows,
    en: start < 0 ? "" : block.en.slice(0, start),
    zh: shared ? block.zh.slice(0, -body.length - 2) : block.zh,
    enOffset: block.en.length - body.length,
    zhOffset: shared ? block.zh.length - body.length : null,
  };
}

export function PaperTable({
  block,
  table,
  marks,
  query,
  edit,
}: {
  block: Block;
  table: NonNullable<ReturnType<typeof splitTable>>;
  marks: Mark[];
  query: string;
  edit: (m: Mark) => void;
}) {
  const annotations = marks.flatMap((m) => {
    const offset = m.side === "zh" ? table.zhOffset : table.enOffset;
    if (offset === null || m.end <= offset) return [];
    return [{ ...m, start: m.start - offset, end: m.end - offset }];
  });
  let cursor = 0;
  function row(cells: string[], index: number) {
    return (
      <tr key={index}>
        {cells.map((value, i) => {
          const Cell = index === 0 ? "th" : "td";
          const offset = cursor;
          cursor += value.length + (i === cells.length - 1 ? 1 : 3);
          return (
            <Cell
              key={i}
              scope={index === 0 ? "col" : undefined}
              data-side="en"
              data-id={block.id}
              data-offset={table.enOffset + offset}
            >
              <Text
                value={value}
                offset={offset}
                q={query}
                marks={annotations}
                edit={(m) => {
                  const original = marks.find((n) => n.id === m.id);
                  if (original) edit(original);
                }}
              />
            </Cell>
          );
        })}
      </tr>
    );
  }
  return (
    <div className="scroll table">
      <table aria-label={block.label}>
        <thead>{row(table.rows[0], 0)}</thead>
        <tbody>{table.rows.slice(1).map((r, i) => row(r, i + 1))}</tbody>
      </table>
    </div>
  );
}
