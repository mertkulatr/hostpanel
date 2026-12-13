<?php

namespace Paymenter\Extensions\Gateways\HavaleEFT\Models;

use App\Models\Invoice;
use App\Models\User;
use Illuminate\Database\Eloquent\Model;

class Notice extends Model
{
    protected $table = 'ext_havale_notices';

    protected $guarded = [];

    protected $casts = ['paid_at' => 'date', 'processed_at' => 'datetime', 'amount' => 'decimal:2'];

    public function invoice()
    {
        return $this->belongsTo(Invoice::class);
    }

    public function user()
    {
        return $this->belongsTo(User::class);
    }

    public function transactionId(): string
    {
        return 'EFT-' . $this->id;
    }
}
