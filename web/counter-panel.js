import { find, table } from './dom.js';
import { counters, sideNames } from './labels.js';

export function drawCounters(entries) {
  const rows = entries.map((row) => [
    `${sideNames[row.side]} ${row.port}`, counters[row.status], row.window?.join('–'), row.tx_mbps, row.rx_mbps,
  ]);
  find('counters').replaceChildren(table(['端口', '证据状态', '窗口（秒）', '发送', '接收'], rows));
}
