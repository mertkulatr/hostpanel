<?php

namespace Paymenter\Extensions\Others\Ekip\Models;

use Illuminate\Database\Eloquent\Model;

class Unvan extends Model
{
    protected $table = 'ext_ekip_unvanlar';

    protected $guarded = ['id'];

    protected $casts = ['yonetici' => 'boolean', 'sira' => 'integer'];

    public function uyeler()
    {
        return $this->hasMany(Uye::class, 'unvan_id');
    }
}
