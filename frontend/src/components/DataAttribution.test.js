// The AR attribution line in the footer (#185: the date reads dd/mm/aaaa). Run with `npm test`.
import test, { after } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

const root = fileURLToPath(new URL('../..', import.meta.url));
const vite = await createServer({
  root,
  appType: 'custom',
  logLevel: 'silent',
  server: { middlewareMode: true, hmr: false, watch: null },
});
after(() => vite.close());
const { AttributionView } = await vite.ssrLoadModule('/src/components/DataAttribution.jsx');

const ELECTION = 'Para os lugares por lista e círculo: Fonte: CNE (1979 a 2005) e SGMAI (2009 a 2025), resultados das eleições para a Assembleia da República.';
const ELECTED = 'Para os deputados eleitos de 1979 a 1991: Fonte: CNE, relação dos deputados eleitos publicada no Diário da República.';

const render = (release) => renderToStaticMarkup(React.createElement(AttributionView, { release }));

test('the footer date reads dd/mm/aaaa', () => {
  const html = render({ source_updated: '2026-10-22', tag: 'data-2026-10-23' });
  assert.ok(html.includes('Fonte: Assembleia da República, dados abertos, atualizados a 22/10/2026.'));
  assert.ok(!html.includes('2026-10-22'));
  assert.match(html, /parlamento-aberto \(data-2026-10-23\)/);
});

test('without a release the footer keeps the source line, with no date', () => {
  const html = render(null);
  assert.ok(html.includes('Fonte: Assembleia da República, dados abertos.'));
  assert.ok(!html.includes('atualizados a'));
});

test('the tag links its release only when it is published (#186)', () => {
  const published = render({ source_updated: '2026-10-22', tag: 'data-2026-10-23', publicado: true });
  assert.match(published, /href="https:\/\/github.com\/rfsbraz\/parlamento-aberto\/releases\/tag\/data-2026-10-23"/);
  const local = render({ source_updated: '2026-10-22', tag: 'data-2026-10-23', publicado: false });
  assert.ok(!local.includes('/releases/tag/'));
  assert.match(local, /href="https:\/\/github.com\/rfsbraz\/parlamento-aberto"[^>]*>parlamento-aberto \(data-2026-10-23\)/);
});

test('the footer credits the CNE, SGMAI and the Diário da República as the methodology does (#296)', () => {
  const t = render({ source_updated: '2026-10-22', tag: 'data-2026-10-23' }).replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
  assert.ok(t.includes(ELECTION));
  assert.ok(t.includes(ELECTED));
  assert.ok(t.includes('Fonte: Assembleia da República, dados abertos, atualizados a 22/10/2026.'));
});
