const byId = id => document.getElementById(id);
const statuses = {starting:'启动中', running:'思考或行动中', calling_tool:'调用工具中', resting:'休息中',
  recovering:'等待重试', failed:'失败', completed:'已完成', stopped:'已停止', not_started:'尚未启动',
  unavailable:'无法读取', container_paused:'容器已暂停', success:'成功', error:'错误', denied:'已拒绝',
  interrupted:'已中断', unknown:'未知'};
function clock(value) {
  if (!value) return '—';
  return new Date(typeof value === 'number' ? value * 1000 : value).toLocaleTimeString();
}
function row(values) {
  const tr = document.createElement('tr');
  for (const value of values) {
    const td = document.createElement('td');
    if (value instanceof Node) td.append(value);
    else td.textContent = value ?? '—';
    tr.append(td);
  }
  return tr;
}
async function refresh() {
  try {
    const response = await fetch('/api/state', {cache:'no-store', signal:AbortSignal.timeout(10000)});
    if (!response.ok) throw Error('HTTP ' + response.status);
    const state = await response.json();
    byId('updated').textContent = state.error || (state.updated ? '更新时间 ' + clock(state.updated) : '正在读取运行状态…');
    byId('agents').replaceChildren(...state.agents.map(a =>
      row([a.display_name, statuses[a.status] || a.status, a.cycle, clock(a.wake_at), a.error])));
    const calls = state.agents.flatMap(a => a.calls.filter(c => c.tool === 'game.command')
      .map(call => ({name:a.display_name, call})));
    calls.sort((a,b) => (b.call.timestamp || '').localeCompare(a.call.timestamp || ''));
    byId('calls').replaceChildren(...calls.slice(0,100).map(({name,call}) => {
      const result = document.createElement('pre');
      result.textContent = call.error || call.result?.result || '—';
      return row([clock(call.timestamp), name, call.arguments?.command, statuses[call.status] || call.status, result]);
    }));
    byId('empty').hidden = calls.length > 0;
    byId('commands').hidden = !calls.length;
  } catch (error) {
    byId('updated').textContent = '监控连接失败，正在重试 · ' + error.message;
  } finally { setTimeout(refresh, 2000); }
}
refresh();
