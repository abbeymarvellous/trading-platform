<?php

namespace App\Jobs;

use App\Mail\GenericMail;
use App\Models\AdminUser;
use App\Models\Pair;
use App\Services\ResendKeyConfigurator;
use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Foundation\Bus\Dispatchable;
use Illuminate\Queue\InteractsWithQueue;
use Illuminate\Queue\SerializesModels;
use Illuminate\Support\Facades\Mail;

class SendStageEventAlert implements ShouldQueue
{
    use Dispatchable, InteractsWithQueue, SerializesModels;

    /**
     * @param  array<string, mixed>  $metadata
     */
    public function __construct(public int $pairId, public string $eventType, public array $metadata = []) {}

    public function handle(ResendKeyConfigurator $resendKeyConfigurator): void
    {
        $resendKeyConfigurator->sync();

        $pair = Pair::query()->find($this->pairId);

        if (! $pair) {
            return;
        }

        $lines = ["Pair: {$pair->symbol} ({$pair->broker_source->value})", "Stage: {$this->eventType}"];

        foreach ($this->metadata as $key => $value) {
            $lines[] = "{$key}: ".(is_scalar($value) ? (string) $value : json_encode($value));
        }

        $mail = new GenericMail(
            subjectLine: "Strategy stage update: {$pair->symbol} - {$this->eventType}",
            heading: "{$pair->symbol}: {$this->eventType}",
            lines: $lines,
        );

        foreach (AdminUser::query()->pluck('email') as $email) {
            Mail::to($email)->queue($mail);
        }
    }
}
