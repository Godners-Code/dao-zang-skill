/**
 * Bundled `dao-zang` skill provider.
 *
 * @module dao-zang-skill
 */
import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import type { Context } from '@deepseek-ai/cordis'
import {
  BUNDLED_SKILL_RANK,
  type SkillCandidate,
  type SkillDefinition,
  type SkillProvider,
} from '@deepseek-ai/dsh-skill'

const PROVIDER_NAME = 'dao-zang'
const SKILL_BODY_URL = new URL('../assets/dao-zang/SKILL.md', import.meta.url)
const RESOURCE_BASE = {
  kind: 'directory',
  path: fileURLToPath(new URL('../assets/dao-zang/', import.meta.url)),
} as const
const INVOCATION = { modelInvocable: true, userInvocable: true } as const
const DESCRIPTION =
  '道藏 DaoZang 知识库离线检索与原文提取。在道藏工作区（含 ChromaDB/ 与 ' +
  'Markdowns/）中按关键词或语义检索 28.5 万段经文，并从原始 Markdown 精确提取' +
  '原文（带行号与命中标记）。完全离线：不调用任何嵌入 API；可选本地 bge-m3 模型' +
  '启用语义检索。'

/* jscpd:ignore-start */
const CANDIDATE: SkillCandidate = {
  name: PROVIDER_NAME,
  description: DESCRIPTION,
  invocation: INVOCATION,
  provider: PROVIDER_NAME,
  source: 'bundled',
  resourceBase: RESOURCE_BASE,
  rank: BUNDLED_SKILL_RANK,
  locator: SKILL_BODY_URL,
}

const provider: SkillProvider = {
  name: PROVIDER_NAME,
  list: () => Promise.resolve([CANDIDATE]),
  async get(_candidate): Promise<SkillDefinition> {
    return {
      name: CANDIDATE.name,
      description: CANDIDATE.description,
      invocation: CANDIDATE.invocation,
      provider: CANDIDATE.provider,
      source: CANDIDATE.source,
      resourceBase: RESOURCE_BASE,
      content: await readFile(SKILL_BODY_URL, 'utf8'),
    }
  },
}

/** Cordis plugin name. */
export const name = 'dao-zang'
/** Service required by the bundled provider. */
export const inject = ['skills']

/** Register the bundled `dao-zang` provider on `ctx.skills`. */
export function apply(ctx: Context): void {
  ctx.skills.registerProvider(() => provider)
}
/* jscpd:ignore-end */
