<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('ext_site_pages', function (Blueprint $table) {
            $table->id();
            $table->string('title');
            $table->string('slug')->unique();
            $table->string('kind', 20)->default('page'); // home | dashboard | page
            $table->json('blocks')->nullable();
            $table->boolean('is_published')->default(true);
            $table->boolean('show_in_nav')->default(false);
            $table->boolean('show_in_footer')->default(false);
            $table->integer('sort')->default(0);
            $table->string('meta_description', 300)->nullable();
            $table->timestamps();
        });

        $now = now();
        $home = require __DIR__ . '/../seed_home.php';
        DB::table('ext_site_pages')->insert([
            ['title' => 'Ana sayfa', 'slug' => 'ana-sayfa', 'kind' => 'home', 'blocks' => json_encode($home['home'], JSON_UNESCAPED_UNICODE),
                'is_published' => true, 'show_in_nav' => false, 'show_in_footer' => false, 'sort' => 0,
                'meta_description' => 'Hızlı, güvenli ve kolay yönetilen web hosting.', 'created_at' => $now, 'updated_at' => $now],
            ['title' => 'Müşteri paneli', 'slug' => 'musteri-paneli', 'kind' => 'dashboard', 'blocks' => json_encode($home['dashboard'], JSON_UNESCAPED_UNICODE),
                'is_published' => true, 'show_in_nav' => false, 'show_in_footer' => false, 'sort' => 0, 'meta_description' => null,
                'created_at' => $now, 'updated_at' => $now],
            ['title' => 'Hakkımızda', 'slug' => 'hakkimizda', 'kind' => 'page', 'blocks' => json_encode($home['about'], JSON_UNESCAPED_UNICODE),
                'is_published' => true, 'show_in_nav' => true, 'show_in_footer' => true, 'sort' => 10, 'meta_description' => null,
                'created_at' => $now, 'updated_at' => $now],
        ]);
    }

    public function down(): void
    {
        Schema::dropIfExists('ext_site_pages');
    }
};
