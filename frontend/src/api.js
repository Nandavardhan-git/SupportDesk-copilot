export async function request(path, options = {}) {
  const response = await fetch('/api' + path, options);
  const data = await response.json();
  if (!response.ok) {
    const message = typeof data.detail === 'string' ? data.detail : data.detail?.[0]?.msg;
    throw new Error(message || 'The request failed. Please try again.');
  }
  return data;
}

export function send(path, method, data) {
  if (data instanceof FormData) return request(path, { method, body: data });
  return request(path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
}
