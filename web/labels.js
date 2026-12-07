import { element } from './dom.js';

export const sideNames = { west: '西端', east: '东端' };
export const carriers = {
  up: ['承载正常', 'good'], holding: ['恢复等待', 'warn'], below_min: ['低于门槛', 'warn'], no_group: ['无可选组', 'bad'],
};
export const ports = {
  isolated: '检修限用', unseen: '未见观测', down: '载波中断', waiting: '同步或收发待就绪',
  peer_unknown: '对端未确认', peer_down: '对端载波或限用', peer_waiting: '对端待就绪',
  peer_mismatch: '对端未互指', key_mismatch: '对端键冲突', speed_mismatch: '双端速率不同', ready: '就绪',
};
export const counters = { first: '初始样本', missing: '当刻缺测', reset: '采集代变化', decreased: '同代计数下降', measured: '可计算' };

export function badge(text, tone) {
  return element('span', text, `badge ${tone}`);
}
