async function send(path, data) {
  const options = data === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: data,
  };
  const response = await fetch(path, options);
  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.error || '请求未完成');
  }
  return response.json();
}

export const get = (path) => send(path);
export const post = (path, data) => send(path, JSON.stringify(data));
export const upload = (path, file) => file.text().then((text) => send(path, text));

export function captureView(action, id, tick) {
  const params = new URLSearchParams({ id });
  if (tick !== undefined) params.set('tick', tick);
  return `/api/${action}?${params}`;
}
