<?php
// Private CLI helpers, never part of the HTTP runtime.
declare(strict_types=1);
if (PHP_SAPI !== 'cli') { http_response_code(404); exit; }

function rolloutNormalizedPath(string $path): string
{
    if (!str_starts_with($path, '/')) { throw new RuntimeException('An absolute private path is required.'); }
    $parts = [];
    foreach (explode('/', $path) as $part) {
        if ($part === '' || $part === '.') { continue; }
        if ($part === '..') { array_pop($parts); } else { $parts[] = $part; }
    }
    return '/' . implode('/', $parts);
}

function rolloutRequirePrivatePath(string $path, string $documentRoot): void
{
    $requested = rolloutNormalizedPath($path);
    // Check each canonical ancestor as well: a public directory symlink can
    // lead back outside the root while still exposing its target over HTTP.
    $ancestor = '';
    foreach (array_filter(explode('/', $requested), 'strlen') as $component) {
        $ancestor .= '/' . $component;
        $canonical = realpath($ancestor);
        if ($canonical !== false && ($canonical === $documentRoot || str_starts_with($canonical, $documentRoot . '/'))) {
            throw new RuntimeException('Private files cannot pass through the document root.');
        }
    }
    $resolved = realpath($path);
    if ($resolved === false) {
        $parent = realpath(dirname($path));
        if ($parent === false) { throw new RuntimeException('The private parent directory must exist.'); }
        $resolved = $parent . '/' . basename($path);
    }
    foreach ([$requested, $resolved] as $candidate) {
        if ($candidate === $documentRoot || str_starts_with($candidate, $documentRoot . '/')) {
            throw new RuntimeException('Private files must be outside the document root, including symlink aliases.');
        }
    }
    if (is_link($path)) { throw new RuntimeException('Private file symlinks are not accepted.'); }
}

function rolloutWriteProtectedFile(string $path, string $contents): void
{
    $mask = umask(0077);
    $handle = null;
    try {
        $handle = @fopen($path, 'x');
        if ($handle === false) { throw new RuntimeException('Cannot create a new protected file.'); }
        if (!chmod($path, 0600)) { throw new RuntimeException('Cannot protect the new file.'); }
        $stat = fstat($handle);
        if ($stat === false || ($stat['mode'] & 0777) !== 0600) {
            throw new RuntimeException('Owner-only file permissions are required before writing.');
        }
        if (fwrite($handle, $contents) !== strlen($contents) || !fflush($handle)) {
            throw new RuntimeException('Protected file write was incomplete; host configuration unchanged.');
        }
    } finally {
        if (is_resource($handle)) { fclose($handle); }
        umask($mask);
    }
}

function rolloutPreserveMetadata(string $path, array $original): void
{
    clearstatcache(true, $path);
    $current = stat($path);
    if ($current === false
        || ($current['uid'] !== $original['uid'] && !chown($path, $original['uid']))
        || ($current['gid'] !== $original['gid'] && !chgrp($path, $original['gid']))
        || !chmod($path, $original['mode'] & 0777)) {
        throw new RuntimeException('Cannot preserve configuration ownership, group and mode; publication refused.');
    }
    clearstatcache(true, $path);
    $final = stat($path);
    if ($final === false || $final['uid'] !== $original['uid'] || $final['gid'] !== $original['gid']
        || ($final['mode'] & 0777) !== ($original['mode'] & 0777)) {
        throw new RuntimeException('Configuration metadata did not match; publication refused.');
    }
}
