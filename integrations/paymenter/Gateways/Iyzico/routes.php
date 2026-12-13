<?php

use Illuminate\Foundation\Http\Middleware\PreventRequestForgery;
use Illuminate\Support\Facades\Route;
use Paymenter\Extensions\Gateways\Iyzico\Iyzico;

Route::match(['get', 'post'], '/extensions/gateways/iyzico/callback/{invoice}', [Iyzico::class, 'callback'])
    ->withoutMiddleware([PreventRequestForgery::class])->middleware('web')->name('extensions.gateways.iyzico.callback');
