import { readFileSync } from 'node:fs'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'

/** Puts scripts, styles, fonts and the icon inside index.html, so the page opens from disk without a server. */
function oneFile(): Plugin {
  return {
    name: 'polsim-one-file',
    enforce: 'post',
    generateBundle: {
      order: 'post', // after Vite has filled in its own placeholders
      handler(_o, bundle) {
        let js = ''
        let css = ''
        for (const [name, f] of Object.entries(bundle)) {
          if (f.type === 'chunk') js += f.code
          else if (name.endsWith('.css')) css += typeof f.source === 'string' ? f.source : new TextDecoder().decode(f.source)
          if (!name.endsWith('.html')) delete bundle[name]
        }
        const page = bundle['index.html']
        if (page?.type !== 'asset') throw new Error('index.html is missing from the build')
        css = css.replace(/,\s*url\(("?)data:font\/woff;[^)]*\)\s*format\([^)]*\)/g, '') // every current browser reads woff2
        const icon = `data:image/svg+xml;base64,${readFileSync('public/favicon.svg').toString('base64')}`
        // Function replacements: the code contains "$&"-like text that a string replacement would interpret.
        page.source = String(page.source)
          .replace(/<script type="module"[^>]*><\/script>/g, '')
          .replace(/<link rel="(stylesheet|modulepreload)"[^>]*>/g, '')
          .replace('href="/favicon.svg"', () => `href="${icon}"`)
          .replace('</head>', () => `<style>${css.replace(/<\/style/gi, '<\\/style')}</style>\n  </head>`)
          .replace('</body>', () => `<!--polsim-data-->\n<script type="module">${js.replace(/<\/script/gi, '<\\/script').replace(/<!--/g, '<\\!--')}</script>\n  </body>`)
      },
    },
  }
}

/** Exported pages hold a real run, so the demo generator and its sample data are left out. */
function noDemo(): Plugin {
  return {
    name: 'polsim-no-demo',
    enforce: 'pre',
    resolveId: (id) => (/\/mock\/(api|player)$/.test(id) ? '\0polsim-no-demo' : null),
    load: (id) => (id === '\0polsim-no-demo' ? 'export const mockApi = {}; export const startMockSource = () => () => {}' : null),
  }
}

/** `pnpm build:export`: the page template for exported runs. The backend adds the data (see api/export.py). */
export default defineConfig({
  mode: 'snapshot',
  plugins: [noDemo(), react(), tailwindcss(), oneFile()],
  publicDir: false,
  build: {
    outDir: 'dist-export',
    assetsInlineLimit: () => true,
    cssCodeSplit: false,
    modulePreload: false,
    chunkSizeWarningLimit: 10_000,
    rolldownOptions: { output: { codeSplitting: false } },
  },
})
