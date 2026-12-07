/** Package the original document-scoped controls alongside the React client. */
// Use esbuild to bundle and minify the browser assets shipped by the application image.
import { build } from 'esbuild';
// Use asynchronous filesystem operations so reads and writes can be awaited without blocking Node.
import { mkdir, readFile, writeFile } from 'node:fs/promises';
// Build filesystem paths and validate asset filenames without depending on the current working directory.
import { basename, dirname, join } from 'node:path';
// Convert this ES module file URL into an operating-system filesystem path.
import { fileURLToPath } from 'node:url';

// Locate app/frontend relative to this script, so callers may run the build from any directory.
const frontend = fileURLToPath(new URL('..', import.meta.url));
// Locate the feature-owned source documents and assets.
const features = join(frontend, 'src', 'features');
// Choose the generated distribution directory; it is recreated by builds and excluded from source packaging.
const dist = join(frontend, 'dist');
// Place compiled JavaScript and stylesheets under dist/assets.
const assets = join(dist, 'assets');
// Map each client screen key to its existing feature HTML document.
const pages = {
  // The main Dashboard screen provides its own source markup, scripts and styles.
  dashboard: 'dashboard/web/index.html',
  // Dashboard configurations is a second screen built from the same feature directory.
  configurations: 'dashboard/web/configurations.html',
  // Locate the Information Hub source document.
  hub: 'hub/web/index.html',
  // Locate the Valuation Desk source document.
  valuation: 'valuation/web/index.html',
  // Read Portfolio metadata/styles even though its screen is rendered by React.
  portfolio: 'portfolio/web/index.html',
  // Locate the Trading Coach source document.
  trading: 'trading/web/index.html',
};
// Reuse these common esbuild options for every generated bundle.
const options = {
  // Resolve imports and include their dependencies in each output bundle.
  bundle: true,
  // Reduce production output size by removing unnecessary whitespace and shortening code.
  minify: true,
  // Emit JavaScript compatible with the ES2022 language target.
  target: 'es2022',
  // Resolve packages for a browser runtime rather than a Node server runtime.
  platform: 'browser',
  // Print build warnings/errors while omitting routine progress messages.
  logLevel: 'warning',
};
// Validate a referenced source asset before reading or bundling it.
const localAsset = (name) => {
  // Require a bare filename made of lowercase letters/hyphens ending in .js or .css; reject directories/URLs.
  if (basename(name) !== name || !/^[a-z-]+\.(js|css)$/.test(name))
    // Fail the build on an unexpected reference instead of reading an arbitrary path.
    throw Error('Unexpected asset: ' + name);
  // Return the validated filename unchanged.
  return name;
};
// Create dist/assets and any missing parents; an existing directory is acceptable.
await mkdir(assets, { recursive: true });
// Collect the screen metadata that the React client will import as a generated module.
const screens = {};
// Process every screen in the declaration order.
for (const [key, page] of Object.entries(pages)) {
  // Resolve the selected screen HTML within the feature source tree.
  const file = join(features, page);
  // Use the HTML directory as the base for relative stylesheet/script references.
  const dir = dirname(file);
  // Read the source HTML as UTF-8 text.
  const html = await readFile(file, 'utf8');
  // Extract the body contents across line breaks; optional chaining leaves missing bodies undefined.
  const body = html.match(/<body>([\s\S]*?)<\/body>/i)?.[1];
  // Require nonempty audited markup without script tags inside its body.
  if (!body || /<script\b/i.test(body))
    // Abort packaging if the document structure differs from the expected safe source format.
    throw Error('Expected the audited feature document body in ' + page);
  // Find stylesheet hrefs in the expected link-tag format and validate each local filename.
  const css = [...html.matchAll(/<link rel="stylesheet" href="([^"]+)"/g)].map((m) =>
    // Capture group 1 holds the href string, which must pass the asset validator.
    localAsset(m[1]),
  );
  // Find external script src values in the expected script-tag format, preserving document order.
  const scripts = [...html.matchAll(/<script\b[^>]*?src="([^"]+)"[^>]*><\/script>/g)].map((m) =>
    // Validate each script filename before it can be read from disk.
    localAsset(m[1]),
  );
  // Give each feature bundle a distinct stable filename prefix.
  const entryName = 'screen-' + key;
  // Build the stylesheet bundle for this screen.
  await build({
    // Apply the shared production bundling options.
    ...options,
    // Supply a generated in-memory entry file rather than creating an intermediate file.
    stdin: {
      // Import the source stylesheets in document order, separated by newline characters.
      contents: css.map((name) => '@import "./' + name + '";').join('\n'),
      // Resolve each generated relative import from the source document directory.
      resolveDir: dir,
      // Parse the generated entry text as CSS.
      loader: 'css',
    },
    // Write the resulting screen stylesheet under dist/assets.
    outfile: join(assets, entryName + '.css'),
  });
  // Portfolio uses its React implementation and therefore needs no legacy script bundle.
  if (key !== 'portfolio') {
    // Valuation's classic scripts intentionally share one lexical scope in their source document.
    // Read legacy source scripts concurrently while Promise.all preserves their original order.
    const source = await Promise.all(scripts.map((name) => readFile(join(dir, name), 'utf8')));
    // Build a JavaScript module from the collected classic scripts.
    await build({
      // Use the same minification, browser and language-target settings.
      ...options,
      // Export the bundle in browser ES-module format.
      format: 'esm',
      // Join scripts with a separating semicolon to avoid cross-file expression joining; retain their shared scope.
      // The sourcefile name labels build diagnostics; resolveDir anchors any relative imports.
      stdin: { contents: source.join('\n;\n'), resolveDir: dir, sourcefile: entryName + '.js' },
      // Write this feature script alongside its stylesheet.
      outfile: join(assets, entryName + '.js'),
    });
  }
  // Record all metadata needed to mount this screen in the shared React shell.
  screens[key] = {
    // Extract the source document title for screen labels; an absent expected title fails the build.
    title: html.match(/<title>([^<]+)<\/title>/i)[1],
    // Portfolio supplies its own markup; other screens retain the audited body minus the old navigation placeholder.
    markup: key === 'portfolio' ? '' : body.replace('<!-- workspace-navigation -->', ''),
    // Use the public URL under which the backend serves this stylesheet.
    css: '/assets/' + entryName + '.css',
    // Use the corresponding module URL, or null when Portfolio has no legacy script to load.
    script: key === 'portfolio' ? null : '/assets/' + entryName + '.js',
  };
}
// Bundle the shared React client after the screen manifest is fully collected.
await build({
  // Reuse common production options.
  ...options,
  // Start dependency traversal at the main TypeScript/React entry point.
  entryPoints: [join(frontend, 'src/main.tsx')],
  // Write the main browser application module.
  outfile: join(assets, 'workspace.js'),
  // Produce an ES module for modern browsers.
  format: 'esm',
  // Use the automatic JSX runtime instead of requiring an explicit React import in every component.
  jsx: 'automatic',
  // Replace this environment expression at build time with the literal production string.
  define: { 'process.env.NODE_ENV': '"production"' },
  // Register the in-memory screen-manifest resolver used by the client import.
  plugins: [
    {
      // Give the esbuild plugin a descriptive diagnostic name.
      name: 'screen-manifest',
      // Install callbacks into esbuild for this build only.
      setup(builder) {
        // Intercept only the special workspace:screens import instead of looking for a real disk module.
        builder.onResolve({ filter: /^workspace:screens$/ }, () => ({
          // Assign the virtual module an internal path identifier.
          path: 'screens',
          // Use a private namespace so unrelated module loads are unaffected.
          namespace: 'workspace',
        }));
        // Generate module contents for requests in that private namespace.
        builder.onLoad({ filter: /.*/, namespace: 'workspace' }, () => ({
          // Serialize the assembled screen records as an exported JavaScript constant.
          contents: 'export const screens = ' + JSON.stringify(screens),
        }));
      },
    },
  ],
});
// Build the small appearance initializer separately so the HTML can run it before the main application paints.
await build({
  // Use the same browser and minification defaults.
  ...options,
  // Read the early theme-selection TypeScript entry point.
  entryPoints: [join(frontend, 'src/shared/theme-init.ts')],
  // Write a standalone early-loading theme initializer asset.
  outfile: join(assets, 'theme-init.js'),
  // Wrap it in an immediately invoked function so it runs as a classic script without module loading.
  format: 'iife',
});
// Copy the root HTML entry into dist after all referenced bundles have been generated.
await writeFile(join(dist, 'index.html'), await readFile(join(frontend, 'index.html')));
