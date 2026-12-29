<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Schema;

/**
 * Aydınlatma metni "kabul edilen" metinlerden ayrılır (yalnızca bilgilendirme), eksik metinler taslak olarak eklenir ve
 * hiç düzenlenmemiş varsayılan metinler güncellenir. Yöneticinin değiştirdiği bir metnin içeriğine dokunulmaz.
 */
return new class extends Migration
{
    /** 2.23 ve öncesinin varsayılan metinlerinin SHA-256 özeti: yalnızca birebir aynıysa yenisi yazılır. */
    private const ESKI = [
        'hosting-hizmet-sozlesmesi' => '4f6017909d757419afe7faf7b6e396743809a6fbc4e615eeff75a8ed2fb05469',
        'aydinlatma-metni' => '2e62ad823583db9ac3616c5a95e2c42d899f3bd170da023c28565773e79a0dd9',
        'kvkk-politikasi' => '04aa8c3242ea31d5a2c77ce3a3e9dbdaff38d10f6f27a5a103ac84e2295a5510',
        'cerez-politikasi' => '80571d0650dcb50046275df9dbccfdd6ae282dfeb4a74b7b00c44e5eea5189bd',
    ];

    public function up(): void
    {
        if (!Schema::hasColumn('ext_yasal_metinler', 'siparis_bilgi')) {
            Schema::table('ext_yasal_metinler', function (Blueprint $t) {
                $t->boolean('siparis_bilgi')->default(false)->after('siparis_onay'); // sepette bilgilendirme olarak gösterilir, kabul istenmez
            });
        }
        if (!Schema::hasColumn('ext_yasal_onaylar', 'tur')) {
            Schema::table('ext_yasal_onaylar', function (Blueprint $t) {
                $t->string('tur', 10)->default('onay'); // onay | bilgi
            });
        }
        DB::table('ext_yasal_metinler')->where('slug', 'aydinlatma-metni')->update(['siparis_onay' => false, 'siparis_bilgi' => true]);

        $now = now();
        foreach (require __DIR__ . '/../../metinler/varsayilan.php' as $i => $m) {
            $icerik = file_get_contents(__DIR__ . '/../../metinler/' . $m['dosya']);
            $var = DB::table('ext_yasal_metinler')->where('slug', $m['slug'])->first();
            if (!$var && !empty($m['taslak'])) {
                $id = DB::table('ext_yasal_metinler')->insertGetId([
                    'baslik' => $m['baslik'], 'slug' => $m['slug'], 'ozet' => $m['ozet'], 'icerik' => $icerik, 'surum' => 1,
                    'yayinda' => false, 'siparis_onay' => $m['siparis_onay'], 'altbilgi' => true, 'sira' => ($i + 1) * 10,
                    'created_at' => $now, 'updated_at' => $now,
                ]);
                DB::table('ext_yasal_surumler')->insert(['metin_id' => $id, 'surum' => 1, 'baslik' => $m['baslik'], 'icerik' => $icerik, 'created_at' => $now]);
            } elseif ($var && isset(self::ESKI[$m['slug']]) && hash('sha256', $var->icerik) === self::ESKI[$m['slug']] && $var->icerik !== $icerik) {
                $surum = $var->surum + 1;
                DB::table('ext_yasal_metinler')->where('id', $var->id)->update(['icerik' => $icerik, 'surum' => $surum, 'updated_at' => $now]);
                DB::table('ext_yasal_surumler')->insert(['metin_id' => $var->id, 'surum' => $surum, 'baslik' => $var->baslik, 'icerik' => $icerik, 'created_at' => $now]);
            }
        }
    }

    public function down(): void
    {
        Schema::table('ext_yasal_onaylar', fn (Blueprint $t) => $t->dropColumn('tur'));
        Schema::table('ext_yasal_metinler', fn (Blueprint $t) => $t->dropColumn('siparis_bilgi'));
    }
};
