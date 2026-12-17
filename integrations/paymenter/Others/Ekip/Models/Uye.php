<?php

namespace Paymenter\Extensions\Others\Ekip\Models;

use App\Models\User;
use Illuminate\Database\Eloquent\Model;

/** Departman üyeliği: bir personel birden fazla departmanda, her birinde farklı unvanla olabilir. */
class Uye extends Model
{
    protected $table = 'ext_ekip_uyeler';

    protected $guarded = ['id'];

    protected static function booted(): void
    {
        // departman sohbet grubu üyelikle birlikte güncellenir
        static::saved(function (Uye $u) {
            $s = $u->departman?->sohbet;
            if ($s) {
                SohbetUye::firstOrCreate(['sohbet_id' => $s->id, 'user_id' => $u->user_id], ['son_okunan_id' => (int) $s->mesajlar()->max('id')]);
                SohbetUye::where('sohbet_id', $s->id)->where('user_id', $u->user_id)
                    ->update(['yonetici' => (bool) $u->unvan?->yonetici]);
            }
        });
        static::deleted(function (Uye $u) {
            $s = Sohbet::where('departman_id', $u->departman_id)->first();
            if ($s) {
                SohbetUye::where('sohbet_id', $s->id)->where('user_id', $u->user_id)->delete();
            }
        });
    }

    public function departman()
    {
        return $this->belongsTo(Departman::class, 'departman_id');
    }

    public function user()
    {
        return $this->belongsTo(User::class);
    }

    public function unvan()
    {
        return $this->belongsTo(Unvan::class, 'unvan_id');
    }
}
