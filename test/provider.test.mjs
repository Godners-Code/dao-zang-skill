import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'

import { Context } from '@deepseek-ai/cordis'
import SkillRegistry from '@deepseek-ai/dsh-skill'

import * as plugin from '../lib/index.js'

test('registers the bundled dao-zang skill on the DSH 0.4 skills service', async () => {
  const ctx = new Context()
  await ctx.plugin(SkillRegistry)
  await ctx.plugin(plugin)

  const summary = (await ctx.skills.list({ cwd: process.cwd() })).find(
    skill => skill.name === 'dao-zang',
  )
  assert.ok(summary, 'dao-zang should be listed')
  assert.equal(summary.provider, 'dao-zang')
  assert.equal(summary.source, 'bundled')
  assert.equal(summary.invocation.modelInvocable, true)
  assert.equal(summary.invocation.userInvocable, true)

  const definition = await ctx.skills.get('dao-zang', { cwd: process.cwd() })
  assert.ok(definition, 'dao-zang should be loadable')
  assert.equal(definition.name, 'dao-zang')
  assert.equal(definition.provider, 'dao-zang')
  assert.equal(definition.source, 'bundled')
  assert.match(definition.description, /道藏/)
  assert.equal(
    definition.content,
    await readFile(new URL('../assets/dao-zang/SKILL.md', import.meta.url), 'utf8'),
  )
})

test('package metadata targets DSH 0.4 without retired invariants', async () => {
  const pkg = JSON.parse(
    await readFile(new URL('../package.json', import.meta.url), 'utf8'),
  )
  assert.equal(pkg.engines.dsh, '^0.4.0-rc.1')
  assert.equal(pkg.peerDependencies['@deepseek-ai/cordis'], '^4.3.0')
  assert.equal(pkg.peerDependencies['@deepseek-ai/dsh-skill'], '^0.4.0-rc.1')
  assert.equal(pkg.peerDependencies['@deepseek-ai/dsh-invariants'], undefined)
  assert.equal(pkg.exports['./invariant'], undefined)
  assert.equal(pkg.files.includes('lib/invariant.js'), false)
})
