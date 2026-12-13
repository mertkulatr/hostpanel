<?php
// Kullanım: php apply-tr.php /var/www/paymenter
$root = rtrim($argv[1] ?? '/var/www/paymenter', '/');
foreach (require __DIR__ . '/tr-overrides.php' as $file => $over) {
    $path = "$root/lang/tr/$file.php";
    $cur = is_file($path) ? require $path : [];
    $new = array_replace_recursive($cur, $over);
    if ($new !== $cur) {
        file_put_contents($path, "<?php\n\nreturn " . var_export($new, true) . ";\n");
        echo "güncellendi: lang/tr/$file.php\n";
    }
}
