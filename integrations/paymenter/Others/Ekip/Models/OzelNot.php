<?php

namespace Paymenter\Extensions\Others\Ekip\Models;

use App\Models\User;
use Illuminate\Database\Eloquent\Model;

/** Müşteri destek talebindeki personel notu: müşteri görmez. */
class OzelNot extends Model
{
    protected $table = 'ext_ekip_ozel_notlar';

    protected $guarded = ['id'];

    protected $casts = ['sabit' => 'boolean'];

    public function user()
    {
        return $this->belongsTo(User::class);
    }

    public function ekler()
    {
        return $this->hasMany(Ek::class, 'sahip_id')->where('sahip_tur', 'not');
    }
}
