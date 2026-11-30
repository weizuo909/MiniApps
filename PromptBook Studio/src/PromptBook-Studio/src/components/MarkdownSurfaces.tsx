// 重量级 Markdown UI 表面层：本文件只通过 React.lazy 动态引入，
// 使 @uiw/react-md-editor 与 react-markdown 相关依赖及其 CSS 进入独立异步 chunk，
// 不进入首屏主包。功能、样式类名与安全策略（rehype-sanitize + skipHtml）与原实现一致。
import MDEditor from '@uiw/react-md-editor';
import '@uiw/react-md-editor/markdown-editor.css';
import '@uiw/react-markdown-preview/markdown.css';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import rehypeSanitize from 'rehype-sanitize';

export function MarkdownEditorSurface({value,onChange}:{value:string;onChange:(v?:string)=>void}){
  return (
    <MDEditor value={value} onChange={onChange} height={420} preview="edit" visibleDragbar={false} textareaProps={{'aria-label':'Markdown 源码编辑'}}/>
  );
}

export function MarkdownPreviewSurface({source}:{source:string}){
  return (
    <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeSanitize]} skipHtml>{source}</ReactMarkdown>
  );
}
