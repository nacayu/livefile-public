#!/usr/bin/env node
'use strict';

// Capture one Livefile /render page with the Puppeteer that ships with the
// Mermaid install. The preview account credentials arrive in the environment
// so they never show up in argv. The output is a 640x400 PNG.

const path = require('path');
const fs = require('fs');

const url = process.argv[2];
const output = process.argv[3];
const modules = process.env.LIVEFILE_PREVIEW_NODE_MODULES || '';
const user = process.env.LIVEFILE_PREVIEW_CAPTURE_USER || '';
const secret = process.env.LIVEFILE_PREVIEW_CAPTURE_SECRET || '';
const chrome = process.env.LIVEFILE_PREVIEW_CHROME || '';

function redact(value) {
  const text = String(value == null ? '' : value);
  return secret ? text.split(secret).join('***') : text;
}

function loadPuppeteer() {
  const names = ['puppeteer', 'puppeteer-core'];
  const errors = [];
  for (const name of names) {
    try {
      return require(path.join(modules, 'node_modules', name));
    } catch (error) {
      errors.push(name + ': ' + (error && error.message ? error.message : error));
    }
  }
  throw new Error('cannot load Puppeteer from ' + modules + ' (' + errors.join('; ') + ')');
}

function originOf(value) {
  try {
    return new URL(value).origin;
  } catch (_) {
    return '';
  }
}


async function main() {
  if (!url || !output) throw new Error('usage: preview_capture.js URL OUTPUT');
  if (!modules) throw new Error('LIVEFILE_PREVIEW_NODE_MODULES is not set');
  const puppeteer = loadPuppeteer();
  const launch = {
    headless: true,
    args: [
      '--no-sandbox',
      '--disable-setuid-sandbox',
      '--disable-dev-shm-usage',
      '--hide-scrollbars',
      '--no-first-run',
      '--force-device-scale-factor=1',
    ],
  };
  if (chrome) launch.executablePath = chrome;
  const browser = await puppeteer.launch(launch);
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(60000);
    await page.setViewport({ width: 640, height: 400, deviceScaleFactor: 1 });
    if (user) {
      // HTTP Basic authentication against the local account store; the
      // browser only sends it to this origin after the 401 challenge.
      await page.authenticate({ username: user, password: secret });
    }
    const response = await page.goto(url, { waitUntil: 'networkidle0', timeout: 60000 });
    if (!response || response.status() >= 400) {
      throw new Error('render returned HTTP ' + (response ? response.status() : 'no response'));
    }
    if (new URL(page.url()).pathname !== new URL(url).pathname) {
      // An unauthenticated request is redirected to the login page. Never
      // store a login page as a document preview.
      throw new Error('render redirected to ' + new URL(page.url()).pathname);
    }
    await page.evaluate(async () => {
      if (document.fonts && document.fonts.ready) await document.fonts.ready;
    });
    // Mermaid is rendered server-side into inline SVG. Wait until every block
    // holds an SVG (or is an explicit fallback) before taking the shot.
    await page.waitForFunction(() => {
      const blocks = Array.from(document.querySelectorAll('.mermaid-block'));
      return blocks.every((block) => (
        block.querySelector('svg') || block.classList.contains('mermaid-fallback')
      ));
    }, { timeout: 15000, polling: 100 }).catch(() => {});
    await page.evaluate(async () => {
      await Promise.all(Array.from(document.images).map((img) => {
        if (img.complete) return null;
        return new Promise((resolve) => {
          img.addEventListener('load', resolve, { once: true });
          img.addEventListener('error', resolve, { once: true });
        });
      }));
    });
    await page.screenshot({ path: output, type: 'png' });
    if (!fs.existsSync(output) || fs.statSync(output).size === 0) {
      throw new Error('screenshot produced no file');
    }
  } finally {
    await browser.close();
  }
}

if (require.main === module) {
  main().catch((error) => {
    const message = error && error.stack ? error.stack : error;
    process.stderr.write('preview capture failed: ' + redact(message) + '\n');
    process.exit(1);
  });
}

module.exports = { originOf };
