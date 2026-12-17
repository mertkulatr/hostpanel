<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        // --- Organizasyon -------------------------------------------------------
        Schema::create('ext_ekip_unvanlar', function (Blueprint $t) {
            $t->id();
            $t->string('ad');
            $t->boolean('yonetici')->default(false); // departmanı yönetir: duyuru, talep düzenleme, üye ekleme
            $t->string('renk', 20)->default('gray');
            $t->integer('sira')->default(0);
            $t->timestamps();
        });

        Schema::create('ext_ekip_departmanlar', function (Blueprint $t) {
            $t->id();
            $t->string('ad');
            $t->foreignId('ust_id')->nullable()->constrained('ext_ekip_departmanlar')->nullOnDelete();
            $t->string('aciklama', 500)->nullable();
            $t->string('renk', 20)->default('primary');
            $t->boolean('musteri_destegi')->default(false); // müşteri destek taleplerinde departman olarak seçilebilir
            $t->boolean('talep_alir')->default(true);       // iç talep açılabilir
            $t->integer('sira')->default(0);
            $t->timestamps();
        });

        Schema::create('ext_ekip_uyeler', function (Blueprint $t) {
            $t->id();
            $t->foreignId('departman_id')->constrained('ext_ekip_departmanlar')->cascadeOnDelete();
            $t->unsignedBigInteger('user_id')->index();
            $t->foreignId('unvan_id')->nullable()->constrained('ext_ekip_unvanlar')->nullOnDelete();
            $t->timestamps();
            $t->unique(['departman_id', 'user_id']);
        });

        // --- Mesajlaşma ---------------------------------------------------------
        Schema::create('ext_ekip_sohbetler', function (Blueprint $t) {
            $t->id();
            $t->string('tur', 10)->default('ozel'); // ozel | grup
            $t->string('ad')->nullable();
            $t->string('aciklama', 500)->nullable();
            $t->foreignId('departman_id')->nullable()->constrained('ext_ekip_departmanlar')->cascadeOnDelete(); // departman sohbeti
            $t->unsignedBigInteger('olusturan_id')->nullable();
            $t->string('ozel_anahtar', 50)->nullable()->unique(); // iki kişilik sohbet: "küçükId-büyükId"
            $t->timestamp('son_mesaj_at')->nullable()->index();
            $t->timestamps();
        });

        Schema::create('ext_ekip_sohbet_uyeleri', function (Blueprint $t) {
            $t->id();
            $t->foreignId('sohbet_id')->constrained('ext_ekip_sohbetler')->cascadeOnDelete();
            $t->unsignedBigInteger('user_id')->index();
            $t->boolean('yonetici')->default(false);
            $t->boolean('sessiz')->default(false);
            $t->unsignedBigInteger('son_okunan_id')->default(0);
            $t->timestamps();
            $t->unique(['sohbet_id', 'user_id']);
        });

        Schema::create('ext_ekip_mesajlar', function (Blueprint $t) {
            $t->id();
            $t->foreignId('sohbet_id')->constrained('ext_ekip_sohbetler')->cascadeOnDelete();
            $t->unsignedBigInteger('user_id')->nullable(); // null: sistem mesajı
            $t->text('metin')->nullable();
            $t->unsignedBigInteger('yanit_id')->nullable();
            $t->timestamp('duzenlendi_at')->nullable();
            $t->timestamp('silindi_at')->nullable();
            $t->timestamps();
            $t->index(['sohbet_id', 'id']);
        });

        // --- Akış -----------------------------------------------------------------
        Schema::create('ext_ekip_gonderiler', function (Blueprint $t) {
            $t->id();
            $t->unsignedBigInteger('user_id');
            $t->string('baslik')->nullable();
            $t->text('metin')->nullable();
            $t->boolean('onemli')->default(false);
            $t->boolean('sabit')->default(false);
            $t->timestamps();
        });

        // gönderinin hedef departmanları; kaydı yoksa herkese açık
        Schema::create('ext_ekip_gonderi_departman', function (Blueprint $t) {
            $t->foreignId('gonderi_id')->constrained('ext_ekip_gonderiler')->cascadeOnDelete();
            $t->foreignId('departman_id')->constrained('ext_ekip_departmanlar')->cascadeOnDelete();
            $t->primary(['gonderi_id', 'departman_id']);
        });

        Schema::create('ext_ekip_yorumlar', function (Blueprint $t) {
            $t->id();
            $t->foreignId('gonderi_id')->constrained('ext_ekip_gonderiler')->cascadeOnDelete();
            $t->unsignedBigInteger('user_id');
            $t->text('metin');
            $t->timestamps();
        });

        // --- Departmanlar arası (iç) talepler --------------------------------------
        Schema::create('ext_ekip_talepler', function (Blueprint $t) {
            $t->id();
            $t->string('konu');
            $t->unsignedBigInteger('olusturan_id');
            $t->string('durum', 20)->default('acik')->index(); // acik | islemde | beklemede | cozuldu
            $t->string('oncelik', 20)->default('normal');      // dusuk | normal | yuksek | acil
            $t->unsignedBigInteger('ticket_id')->nullable()->index(); // ilgili müşteri destek talebi
            $t->text('cozum')->nullable(); // çözüldüğünde: diğer departmanlar için bilgi notu
            $t->timestamp('cozuldu_at')->nullable();
            $t->timestamps();
        });

        Schema::create('ext_ekip_talep_departman', function (Blueprint $t) {
            $t->foreignId('talep_id')->constrained('ext_ekip_talepler')->cascadeOnDelete();
            $t->foreignId('departman_id')->constrained('ext_ekip_departmanlar')->cascadeOnDelete();
            $t->primary(['talep_id', 'departman_id']);
        });

        Schema::create('ext_ekip_talep_kisi', function (Blueprint $t) {
            $t->foreignId('talep_id')->constrained('ext_ekip_talepler')->cascadeOnDelete();
            $t->unsignedBigInteger('user_id')->index();
            $t->primary(['talep_id', 'user_id']);
        });

        Schema::create('ext_ekip_talep_mesajlar', function (Blueprint $t) {
            $t->id();
            $t->foreignId('talep_id')->constrained('ext_ekip_talepler')->cascadeOnDelete();
            $t->unsignedBigInteger('user_id')->nullable();
            $t->string('tur', 10)->default('mesaj'); // mesaj | sistem
            $t->text('metin')->nullable();
            $t->timestamps();
        });

        // --- Ortak: ekler, tepkiler, bildirimler, ayarlar, özel notlar ----------------
        Schema::create('ext_ekip_ekler', function (Blueprint $t) {
            $t->id();
            $t->uuid('uuid')->unique();
            $t->string('sahip_tur', 20); // mesaj | gonderi | talep_mesaj | not
            $t->unsignedBigInteger('sahip_id');
            $t->unsignedBigInteger('user_id');
            $t->string('yol');
            $t->string('ad');
            $t->string('mime', 120);
            $t->unsignedBigInteger('boyut')->default(0);
            $t->timestamps();
            $t->index(['sahip_tur', 'sahip_id']);
        });

        Schema::create('ext_ekip_tepkiler', function (Blueprint $t) {
            $t->id();
            $t->string('hedef_tur', 20); // mesaj | gonderi | yorum
            $t->unsignedBigInteger('hedef_id');
            $t->unsignedBigInteger('user_id');
            $t->string('emoji', 16);
            $t->timestamps();
            $t->unique(['hedef_tur', 'hedef_id', 'user_id', 'emoji'], 'ext_ekip_tepki_tekil');
        });

        Schema::create('ext_ekip_bildirimler', function (Blueprint $t) {
            $t->id();
            $t->unsignedBigInteger('user_id');
            $t->string('tur', 20);
            $t->string('anahtar', 60)->nullable(); // aynı konudaki okunmamış bildirimler tek satırda toplanır
            $t->string('baslik');
            $t->string('metin', 500)->nullable();
            $t->string('url', 500)->nullable();
            $t->unsignedInteger('sayi')->default(1);
            $t->timestamp('okundu_at')->nullable();
            $t->timestamps();
            $t->index(['user_id', 'okundu_at']);
            $t->index(['user_id', 'updated_at']);
        });

        Schema::create('ext_ekip_ayarlar', function (Blueprint $t) {
            $t->unsignedBigInteger('user_id')->primary();
            $t->boolean('ses')->default(true);
            $t->boolean('masaustu')->default(false);
            $t->boolean('rahatsiz_etme')->default(false);
            $t->timestamp('son_gorulme')->nullable();
            $t->unsignedBigInteger('aktif_sohbet_id')->nullable();
            $t->timestamp('akis_goruldu_at')->nullable();
            $t->timestamps();
        });

        // müşteri destek talebinde yalnızca personelin gördüğü notlar
        Schema::create('ext_ekip_ozel_notlar', function (Blueprint $t) {
            $t->id();
            $t->unsignedBigInteger('ticket_id')->index();
            $t->unsignedBigInteger('user_id');
            $t->text('metin');
            $t->boolean('sabit')->default(false);
            $t->timestamps();
        });

        $this->varsayilanlar();
    }

    /** Başlangıç unvanları ve mevcut destek departmanlarından departmanlar. */
    private function varsayilanlar(): void
    {
        $now = now();
        DB::table('ext_ekip_unvanlar')->insert([
            ['ad' => 'Departman Yöneticisi', 'yonetici' => true, 'renk' => 'danger', 'sira' => 1, 'created_at' => $now, 'updated_at' => $now],
            ['ad' => 'Departman Temsilcisi', 'yonetici' => false, 'renk' => 'warning', 'sira' => 2, 'created_at' => $now, 'updated_at' => $now],
            ['ad' => 'Uzman', 'yonetici' => false, 'renk' => 'info', 'sira' => 3, 'created_at' => $now, 'updated_at' => $now],
            ['ad' => 'Personel', 'yonetici' => false, 'renk' => 'gray', 'sira' => 4, 'created_at' => $now, 'updated_at' => $now],
        ]);

        $ayar = DB::table('settings')->where('key', 'ticket_departments')->value('value');
        $adlar = array_values(array_filter(array_map('trim', (array) json_decode((string) $ayar, true))));
        foreach ($adlar as $i => $ad) {
            $id = DB::table('ext_ekip_departmanlar')->insertGetId([
                'ad' => $ad, 'musteri_destegi' => true, 'talep_alir' => true, 'renk' => 'primary', 'sira' => $i + 1,
                'created_at' => $now, 'updated_at' => $now,
            ]);
            DB::table('ext_ekip_sohbetler')->insert([
                'tur' => 'grup', 'ad' => $ad, 'departman_id' => $id, 'aciklama' => 'Departman sohbeti: üyeler otomatik eklenir.',
                'created_at' => $now, 'updated_at' => $now,
            ]);
        }
    }

    public function down(): void
    {
        foreach ([
            'ext_ekip_ozel_notlar', 'ext_ekip_ayarlar', 'ext_ekip_bildirimler', 'ext_ekip_tepkiler', 'ext_ekip_ekler',
            'ext_ekip_talep_mesajlar', 'ext_ekip_talep_kisi', 'ext_ekip_talep_departman', 'ext_ekip_talepler',
            'ext_ekip_yorumlar', 'ext_ekip_gonderi_departman', 'ext_ekip_gonderiler',
            'ext_ekip_mesajlar', 'ext_ekip_sohbet_uyeleri', 'ext_ekip_sohbetler',
            'ext_ekip_uyeler', 'ext_ekip_departmanlar', 'ext_ekip_unvanlar',
        ] as $t) {
            Schema::dropIfExists($t);
        }
    }
};
