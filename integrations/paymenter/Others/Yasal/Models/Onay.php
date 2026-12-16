<?php

namespace Paymenter\Extensions\Others\Yasal\Models;

use App\Models\Order;
use App\Models\User;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\BelongsTo;

/** Müşterinin bir siparişte onayladığı yasal metin sürümü (tarih, IP, tarayıcı ile). */
class Onay extends Model
{
    protected $table = 'ext_yasal_onaylar';

    protected $guarded = [];

    public $timestamps = false;

    protected $casts = ['created_at' => 'datetime'];

    public function user(): BelongsTo
    {
        return $this->belongsTo(User::class);
    }

    public function order(): BelongsTo
    {
        return $this->belongsTo(Order::class);
    }

    public function metin(): BelongsTo
    {
        return $this->belongsTo(Metin::class, 'metin_id');
    }

    public function surumKaydi(): ?Surum
    {
        return Surum::where('metin_id', $this->metin_id)->where('surum', $this->surum)->first();
    }
}
