import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'

// react-markdown passes the AST `node` to every renderer; drop it so it never reaches the DOM.
function clean<T extends { node?: unknown }>(props: T): Omit<T, 'node'> {
  const rest = { ...props }
  delete rest.node
  return rest
}

// Raw HTML is never rendered: react-markdown ignores it by default and we do not add rehype-raw.
const components: Components = {
  p: (props) => <p className="my-2 first:mt-0 last:mb-0" {...clean(props)} />,
  strong: (props) => <strong className="font-semibold text-gray-900" {...clean(props)} />,
  em: (props) => <em className="italic" {...clean(props)} />,
  ul: (props) => <ul className="my-2 list-disc pl-5 space-y-1" {...clean(props)} />,
  ol: (props) => <ol className="my-2 list-decimal pl-5 space-y-1" {...clean(props)} />,
  li: (props) => <li className="pl-0.5" {...clean(props)} />,
  a: (props) => (
    <a
      className="text-indigo-600 underline underline-offset-2 hover:text-indigo-800"
      target="_blank"
      rel="noopener noreferrer"
      {...clean(props)}
    />
  ),
  code: (props) => (
    <code className="rounded bg-indigo-50 px-1 py-0.5 font-mono text-[0.85em] text-indigo-800" {...clean(props)} />
  ),
  pre: (props) => (
    <pre
      className="my-2 overflow-x-auto rounded-lg bg-indigo-50 p-3 text-xs [&_code]:bg-transparent [&_code]:p-0"
      {...clean(props)}
    />
  ),
  blockquote: (props) => (
    <blockquote className="my-2 border-l-4 border-indigo-200 pl-3 text-gray-600" {...clean(props)} />
  ),
  h1: (props) => <h1 className="mt-3 mb-2 text-base font-semibold" {...clean(props)} />,
  h2: (props) => <h2 className="mt-3 mb-2 text-base font-semibold" {...clean(props)} />,
  h3: (props) => <h3 className="mt-3 mb-1.5 text-sm font-semibold" {...clean(props)} />,
  hr: (props) => <hr className="my-3 border-indigo-100" {...clean(props)} />,
  table: (props) => (
    <div className="my-2 overflow-x-auto">
      <table className="w-full border-collapse text-left text-xs" {...clean(props)} />
    </div>
  ),
  thead: (props) => <thead className="bg-indigo-50" {...clean(props)} />,
  th: (props) => (
    <th className="border border-indigo-200 px-3 py-1.5 font-semibold text-gray-900" {...clean(props)} />
  ),
  td: (props) => <td className="border border-indigo-200 px-3 py-1.5" {...clean(props)} />,
}

export function MarkdownMessage({ content }: { content: string }) {
  return (
    <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
      {content}
    </ReactMarkdown>
  )
}
