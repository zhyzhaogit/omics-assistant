import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

type MarkdownDensity = "chat" | "preview" | "compact";

interface MarkdownRendererProps {
  content: string;
  density?: MarkdownDensity;
  className?: string;
}

function densityClass(density: MarkdownDensity): string {
  if (density === "preview") return "biomni-markdown-preview";
  if (density === "compact") return "biomni-markdown-compact";
  return "biomni-markdown-chat";
}

const markdownComponents: Components = {
  h1: ({ ...props }) => <h1 {...props} />,
  h2: ({ ...props }) => <h2 {...props} />,
  h3: ({ ...props }) => <h3 {...props} />,
  h4: ({ ...props }) => <h4 {...props} />,
  p: ({ ...props }) => <p {...props} />,
  strong: ({ ...props }) => <strong {...props} />,
  em: ({ ...props }) => <em {...props} />,
  ul: ({ ...props }) => <ul {...props} />,
  ol: ({ ...props }) => <ol {...props} />,
  li: ({ ...props }) => <li {...props} />,
  blockquote: ({ ...props }) => <blockquote {...props} />,
  hr: ({ ...props }) => <hr {...props} />,
  table: ({ ...props }) => (
    <div className="biomni-markdown-table-wrap">
      <table {...props} />
    </div>
  ),
  thead: ({ ...props }) => <thead {...props} />,
  tbody: ({ ...props }) => <tbody {...props} />,
  tr: ({ ...props }) => <tr {...props} />,
  th: ({ ...props }) => <th {...props} />,
  td: ({ ...props }) => <td {...props} />,
  pre: ({ ...props }) => <pre {...props} />,
  code: ({ className, ...props }) => (
    <code className={className} {...props} />
  ),
  a: ({ href, ...props }) => (
    <a
      href={href}
      target={href?.startsWith("#") ? undefined : "_blank"}
      rel={href?.startsWith("#") ? undefined : "noreferrer noopener"}
      {...props}
    />
  ),
};

export function MarkdownRenderer({
  content,
  density = "chat",
  className = "",
}: MarkdownRendererProps) {
  const rootClassName = ["biomni-markdown", densityClass(density), className]
    .filter(Boolean)
    .join(" ");

  return (
    <div className={rootClassName}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={markdownComponents}
        allowElement={(element) => !["script", "style"].includes(element.tagName)}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
