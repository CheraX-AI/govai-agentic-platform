const fs = require('node:fs');
const path = require('node:path');
const Module = require('node:module');

const repository = fs.realpathSync(path.resolve(__dirname, '../..'));

// Test-only loader for repository-owned TS fixtures, never answers or input.
// Compile through Node's normal module machinery, not eval/new Function. This
// is not a security sandbox; the same trusted source is executed by the tests.
function compileFixture(filename, ts, resolveDependency, target, jsx = false) {
  const file = fs.realpathSync(filename);
  const relative = path.relative(repository, file);
  if (relative.startsWith('..') || path.isAbsolute(relative) || !/\.tsx?$/.test(file) || relative.split(path.sep).includes('node_modules')) {
    throw new Error('Test fixture must be a TypeScript file inside this repository');
  }
  const unit = new Module(file);
  unit.filename = file;
  unit.exports = target.exports;
  unit.require = resolveDependency;
  const compilerOptions = { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 };
  if (jsx) compilerOptions.jsx = ts.JsxEmit.ReactJSX;
  const compiled = ts.transpileModule(fs.readFileSync(file, 'utf8'), { compilerOptions, fileName: file }).outputText;
  unit._compile(compiled, file);
  target.exports = unit.exports;
  return target.exports;
}

module.exports = { compileFixture };
