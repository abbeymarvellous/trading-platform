<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('licensed_accounts', function (Blueprint $table) {
            $table->id();
            $table->foreignId('subscriber_id')->constrained()->cascadeOnDelete();
            $table->string('mt5_account_number');
            $table->string('broker_name');
            $table->string('account_token')->unique();
            $table->boolean('is_active')->default(true);
            $table->timestamp('registered_at')->nullable();
            // Last-seen geolocation, used by the rolling-window abuse-detection check.
            $table->string('last_seen_ip')->nullable();
            $table->string('last_seen_country_code', 2)->nullable();
            $table->timestamp('last_seen_at')->nullable();
            $table->string('last_reported_ea_version')->nullable();
            $table->timestamps();
            $table->softDeletes();

            $table->index('subscriber_id');
            $table->index(['is_active']);
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('licensed_accounts');
    }
};
