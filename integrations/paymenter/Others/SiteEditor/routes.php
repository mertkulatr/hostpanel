<?php

use Illuminate\Support\Facades\Route;
use Paymenter\Extensions\Others\SiteEditor\Livewire\Show;

Route::group(['middleware' => ['web']], function () {
    Route::get('/sayfa/{slug}', Show::class)->where('slug', '[A-Za-z0-9-]+')->name('site.page');
});
