import type { DetailedHTMLProps, HTMLAttributes } from 'react'

// error-ui/nixie-menu.js 定义的页头时钟菜单
declare module 'react' {
  namespace JSX {
    interface IntrinsicElements {
      'eu-nixie-menu': DetailedHTMLProps<HTMLAttributes<HTMLElement>, HTMLElement> & { current?: string }
    }
  }
}
