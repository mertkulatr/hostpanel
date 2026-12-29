<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('ext_yasal_metinler', function (Blueprint $t) {
            $t->id();
            $t->string('baslik');
            $t->string('slug')->unique();
            $t->string('ozet', 500)->nullable();
            $t->longText('icerik');
            $t->unsignedInteger('surum')->default(1);
            $t->boolean('yayinda')->default(true);
            $t->boolean('siparis_onay')->default(false); // sepette okunup onaylanması zorunlu
            $t->boolean('altbilgi')->default(true);
            $t->integer('sira')->default(0);
            $t->timestamps();
        });

        // Her içerik değişikliğinde metnin o anki hali saklanır: müşterinin hangi metni onayladığı kanıtlanabilir
        Schema::create('ext_yasal_surumler', function (Blueprint $t) {
            $t->id();
            $t->foreignId('metin_id')->constrained('ext_yasal_metinler')->cascadeOnDelete();
            $t->unsignedInteger('surum');
            $t->string('baslik');
            $t->longText('icerik');
            $t->timestamp('created_at')->nullable();
            $t->unique(['metin_id', 'surum']);
        });

        Schema::create('ext_yasal_onaylar', function (Blueprint $t) {
            $t->id();
            $t->unsignedBigInteger('user_id')->index();
            $t->unsignedBigInteger('order_id')->nullable()->index();
            $t->unsignedBigInteger('metin_id')->nullable();
            $t->string('slug');
            $t->string('baslik');
            $t->unsignedInteger('surum');
            $t->string('ozet_hash', 64)->nullable(); // onaylanan (firma bilgileri işlenmiş) metnin sha256 özeti
            $t->string('ip', 45)->nullable();
            $t->string('user_agent', 500)->nullable();
            $t->timestamp('created_at')->nullable();
        });

        $now = now();
        foreach (require __DIR__ . '/../../metinler/varsayilan.php' as $i => $m) {
            if (!empty($m['taslak'])) {
                continue; // sonraki göç taslak olarak ekler
            }
            $icerik = file_get_contents(__DIR__ . '/../../metinler/' . $m['dosya']);
            $id = DB::table('ext_yasal_metinler')->insertGetId([
                'baslik' => $m['baslik'], 'slug' => $m['slug'], 'ozet' => $m['ozet'], 'icerik' => $icerik, 'surum' => 1,
                'yayinda' => true, 'siparis_onay' => $m['siparis_onay'], 'altbilgi' => true, 'sira' => ($i + 1) * 10,
                'created_at' => $now, 'updated_at' => $now,
            ]);
            DB::table('ext_yasal_surumler')->insert(['metin_id' => $id, 'surum' => 1, 'baslik' => $m['baslik'], 'icerik' => $icerik, 'created_at' => $now]);
        }
    }

    public function down(): void
    {
        Schema::dropIfExists('ext_yasal_onaylar');
        Schema::dropIfExists('ext_yasal_surumler');
        Schema::dropIfExists('ext_yasal_metinler');
    }
};
