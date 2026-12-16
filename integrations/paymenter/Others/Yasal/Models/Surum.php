<?php

namespace Paymenter\Extensions\Others\Yasal\Models;

use Illuminate\Database\Eloquent\Model;

class Surum extends Model
{
    protected $table = 'ext_yasal_surumler';

    protected $guarded = [];

    public $timestamps = false;

    protected $casts = ['created_at' => 'datetime'];
}
