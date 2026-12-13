<?php

namespace Paymenter\Extensions\Others\Yonetim\Livewire;

use App\Actions\Auth\Login as LoginAction;
use App\Models\User;
use App\Traits\Captchable;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\Hash;
use Illuminate\Support\Facades\RateLimiter;
use Illuminate\Support\Facades\Session;
use Livewire\Component;

/** Yöneticiye özel giriş: yalnızca yönetici rolü olan hesaplar girebilir. */
class Login extends Component
{
    use Captchable;

    public string $email = '';

    public string $password = '';

    public bool $remember = false;

    public function mount()
    {
        $u = Auth::user();
        if ($u) {
            return $this->redirect($u->role ? url('/admin') : route('dashboard'));
        }
    }

    public function submit(LoginAction $login)
    {
        $this->captcha();
        $this->validate(['email' => 'required|email', 'password' => 'required'], [], ['email' => 'e-posta', 'password' => 'şifre']);
        $key = 'admin-login:' . strtolower($this->email) . ':' . request()->ip();
        if (RateLimiter::tooManyAttempts($key, 5)) {
            $this->addError('email', 'Çok fazla deneme. ' . RateLimiter::availableIn($key) . ' saniye sonra tekrar deneyin.');

            return;
        }
        RateLimiter::increment($key, 300);

        $user = User::where('email', $this->email)->first();
        // yönetici olmayanlar için de aynı hata: hesabın varlığı/rolü belli olmasın
        if (!$user || !Hash::check($this->password, $user->password) || !$user->role) {
            $this->addError('email', 'E-posta veya şifre hatalı ya da bu hesabın yönetim yetkisi yok.');

            return;
        }
        if ($user->tfa_secret) {
            Session::put('2fa', ['user_id' => $user->id, 'remember' => $this->remember, 'expires' => now()->addMinutes(5)]);
            session()->put('url.intended', url('/admin'));

            return $this->redirect(route('2fa'));
        }
        RateLimiter::clear($key);
        $login->execute($user, $this->remember);

        return $this->redirect(url('/admin'));
    }

    public function render()
    {
        return view('yonetim::login')->layout('yonetim::layout')->title('Yönetici girişi');
    }
}
