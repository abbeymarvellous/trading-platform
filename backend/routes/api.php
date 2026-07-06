<?php

use App\Http\Controllers\Admin\AbuseSuspensionController;
use App\Http\Controllers\Admin\AnnouncementController;
use App\Http\Controllers\Admin\AuditLogController;
use App\Http\Controllers\Admin\AuthController as AdminAuthController;
use App\Http\Controllers\Admin\EaVersionController;
use App\Http\Controllers\Admin\FeedHealthController;
use App\Http\Controllers\Admin\PairController;
use App\Http\Controllers\Admin\PerformanceController as AdminPerformanceController;
use App\Http\Controllers\Admin\PlatformSettingController;
use App\Http\Controllers\Admin\SignalFeedController;
use App\Http\Controllers\Admin\SubscriberController as AdminSubscriberController;
use App\Http\Controllers\Admin\SupportTicketController as AdminSupportTicketController;
use App\Http\Controllers\Ea\AcknowledgeSignalController;
use App\Http\Controllers\Ea\PendingSignalsController;
use App\Http\Controllers\Ea\TpUpdateController;
use App\Http\Controllers\Ea\TradeStatusController;
use App\Http\Controllers\Internal\ConfigController;
use App\Http\Controllers\Internal\HealthCheckController;
use App\Http\Controllers\Internal\PairEventController;
use App\Http\Controllers\Internal\SignalController;
use App\Http\Controllers\Subscriber\AuthController;
use App\Http\Controllers\Subscriber\LicensedAccountController;
use App\Http\Controllers\Subscriber\NotificationController;
use App\Http\Controllers\Subscriber\PaystackWebhookController;
use App\Http\Controllers\Subscriber\PerformanceController;
use App\Http\Controllers\Subscriber\SignalExplanationController;
use App\Http\Controllers\Subscriber\SubscriberSettingController;
use App\Http\Controllers\Subscriber\SupportTicketController;
use App\Http\Controllers\Subscriber\TradeLogController;
use Illuminate\Support\Facades\Route;

// Python analyzer -> backend. Secured with a shared bearer token, not per-user auth.
Route::prefix('internal')->middleware(['auth.analyzer', 'throttle:analyzer'])->group(function () {
    Route::post('/signals', [SignalController::class, 'store']);
    Route::post('/pairs/{pair}/events', [PairEventController::class, 'store']);
    Route::post('/health-check', [HealthCheckController::class, 'store']);
    Route::get('/config', [ConfigController::class, 'index']);
});

// Subscriber EAs -> backend. Authenticated via (license_key, account_token), not Sanctum.
Route::prefix('ea')->middleware(['auth.ea', 'throttle:ea'])->group(function () {
    Route::get('/pending-signals', [PendingSignalsController::class, 'index']);
    Route::post('/trades/{tradeLog}/tp-updated', [TpUpdateController::class, 'update']);
    Route::post('/signals/{signal}/acknowledge', [AcknowledgeSignalController::class, 'store']);
    Route::post('/trades/{tradeLog}/status', [TradeStatusController::class, 'update']);
});

// Paystack calls this directly -- signature-verified inside the controller, not
// behind Sanctum, since there's no subscriber session to authenticate against.
Route::post('/webhooks/paystack', [PaystackWebhookController::class, 'handle']);

Route::prefix('subscriber')->group(function () {
    Route::post('/register', [AuthController::class, 'register'])->middleware('throttle:auth');
    Route::post('/login', [AuthController::class, 'login'])->middleware('throttle:auth');

    Route::middleware(['auth:subscriber', 'auth.subscriber', 'throttle:subscriber-api'])->group(function () {
        Route::post('/logout', [AuthController::class, 'logout']);

        Route::post('/accounts', [LicensedAccountController::class, 'store']);
        Route::post('/accounts/{account}/add-slot', [LicensedAccountController::class, 'addSlot']);

        Route::get('/settings', [SubscriberSettingController::class, 'show']);
        Route::put('/settings', [SubscriberSettingController::class, 'update']);

        Route::get('/trades', [TradeLogController::class, 'index']);
        Route::post('/trades/{tradeLog}/confirm-tp', [TradeLogController::class, 'confirmTp']);

        Route::get('/performance', [PerformanceController::class, 'index']);

        Route::get('/signals/{signal}/explanation', [SignalExplanationController::class, 'show']);

        Route::get('/notifications', [NotificationController::class, 'index']);
        Route::post('/notifications/{notification}/read', [NotificationController::class, 'read']);

        Route::get('/support-tickets', [SupportTicketController::class, 'index']);
        Route::post('/support-tickets', [SupportTicketController::class, 'store']);
        Route::get('/support-tickets/{supportTicket}', [SupportTicketController::class, 'show']);
        Route::post('/support-tickets/{supportTicket}/messages', [SupportTicketController::class, 'storeMessage']);
    });
});

Route::prefix('admin')->group(function () {
    Route::post('/login', [AdminAuthController::class, 'login'])->middleware('throttle:auth');

    Route::middleware(['auth:admin', 'auth.admin', 'throttle:admin-api'])->group(function () {
        Route::post('/logout', [AdminAuthController::class, 'logout']);

        Route::apiResource('pairs', PairController::class);

        Route::get('/platform-settings', [PlatformSettingController::class, 'index']);
        Route::post('/platform-settings', [PlatformSettingController::class, 'store']);
        Route::get('/platform-settings/{key}', [PlatformSettingController::class, 'show']);
        Route::put('/platform-settings/{key}', [PlatformSettingController::class, 'update']);
        Route::delete('/platform-settings/{key}', [PlatformSettingController::class, 'destroy']);

        Route::get('/subscribers', [AdminSubscriberController::class, 'index']);
        Route::get('/subscribers/{subscriber}', [AdminSubscriberController::class, 'show']);
        Route::post('/subscribers/{subscriber}/suspend', [AdminSubscriberController::class, 'suspend']);
        Route::post('/subscribers/{subscriber}/reactivate', [AdminSubscriberController::class, 'reactivate']);
        Route::post('/subscribers/{subscriber}/issue-license', [AdminSubscriberController::class, 'issueLicense']);
        Route::post('/subscribers/{subscriber}/revoke-license', [AdminSubscriberController::class, 'revokeLicense']);

        Route::get('/ea-versions', [EaVersionController::class, 'index']);
        Route::post('/ea-versions', [EaVersionController::class, 'store']);

        Route::get('/feed-health', [FeedHealthController::class, 'index']);

        Route::get('/suspended-accounts', [AbuseSuspensionController::class, 'index']);
        Route::post('/suspended-accounts/{licensedAccount}/reinstate', [AbuseSuspensionController::class, 'reinstate']);

        Route::get('/audit-logs', [AuditLogController::class, 'index']);

        Route::get('/signals', [SignalFeedController::class, 'index']);

        Route::get('/performance', [AdminPerformanceController::class, 'index']);

        Route::post('/announcements', [AnnouncementController::class, 'store']);
        Route::get('/announcements', [AnnouncementController::class, 'index']);

        Route::get('/support-tickets', [AdminSupportTicketController::class, 'index']);
        Route::get('/support-tickets/{supportTicket}', [AdminSupportTicketController::class, 'show']);
        Route::put('/support-tickets/{supportTicket}', [AdminSupportTicketController::class, 'update']);
        Route::post('/support-tickets/{supportTicket}/messages', [AdminSupportTicketController::class, 'storeMessage']);
    });
});
