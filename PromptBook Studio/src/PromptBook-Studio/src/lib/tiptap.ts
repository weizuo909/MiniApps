import type {TiptapNode} from '../types';
const BLOCK=new Set(['blockquote','bulletList','orderedList','listItem']);
export function textOf(node:TiptapNode|null|undefined):string{
  if(!node)return '';
  if(node.type==='hardBreak')return '\n';
  if(typeof node.text==='string')return node.text;
  const parts=(node.content||[]).map(textOf).filter(s=>s.length>0);
  if(node.type==='doc')return parts.join('\n\n');
  if(BLOCK.has(node.type))return parts.join('\n');
  return parts.join('');
}
