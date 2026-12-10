import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';

export const name = 'course-review-selftest';
export const inject = ['skills'];

export function apply(ctx){
  const path = fileURLToPath(new URL('SKILL.md',import.meta.url));
  const markdown = readFileSync(path,'utf8');
  const [,frontmatter,content] = /^---\r?\n([\s\S]*?)\r?\n---\r?\n([\s\S]+)$/.exec(markdown) ?? [];
  const description = frontmatter?.match(/^description: (.+)$/m)?.[1];
  if (!description || !content) throw new Error('Invalid course-review-selftest SKILL.md');
  const summary = {name,description,path,source:'bundled',provider:name,
    resourceBase:{kind:'directory',path:fileURLToPath(new URL('.',import.meta.url))},
    invocation:{modelInvocable:true,userInvocable:true}};
  ctx.skills.registerProvider(() => ({
    name,
    async list(){ return [{...summary,rank:600,locator:path}]; },
    async get(){ return {...summary,content}; },
  }));
}
