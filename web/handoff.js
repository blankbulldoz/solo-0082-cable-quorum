import { get } from './api.js';
import { element, find, note } from './dom.js';

export async function updateReceipts() {
  const records = await get('/api/receipts');
  const rows = records.map((row) => {
    const line = element('div', null, 'receipt-row');
    const label = element('div', row.title);
    label.append(element('small', row.id.slice(0, 20)));
    const link = element('a', '下载 JSON', 'button');
    link.href = `/api/receipts/${row.id}`;
    link.download = `cable-quorum-${row.id.slice(0, 12)}.json`;
    line.append(label, link);
    return line;
  });
  find('receipts').replaceChildren(...(rows.length ? rows : [note('暂无封存件')]));
}
