// Inserted inside the private worker's OssServeConfigurator, not the ordinary bw CLI.
if (process.argv.length === 5 && process.argv[2] === 'serve' &&
    process.argv[3] === '--hostname' && /^fd\+connected:\/\/\d+$/.test(process.argv[4])) {
    router.post('/hardware/:operation', async ctx => {
        try {
            const {password, secret} = ctx.request.body;
            const op = ctx.params.operation;
            if (ctx.req.socket.remoteFamily || !['enroll', 'unlock', 'forget'].includes(op)) throw Error();
            if (op !== 'forget' && (typeof secret !== 'string' || !/^[0-9a-f]{64}$/.test(secret))) throw Error();
            const services = this.serviceContainer;
            const account = await (0, external_rxjs_namespaceObject.firstValueFrom)(services.accountService.activeAccount$);
            if (op === 'unlock') {
                await this.unlockCommand.setNewSessionKey();
                await services.unlockService.unlockWithPin(account.id, secret);
            } else {
                // Enrollment is never authorized by an existing unlocked session alone.
                if (typeof password !== 'string' || !password.length) throw Error();
                if (!(await this.unlockCommand.run(password, {})).success) throw Error();
                if (op === 'enroll') await services.pinService.setPin(secret, 'BeforeFirstUnlock', account.id);
                else await services.pinService.unsetPin(account.id);
            }
            ctx.body = {success: true};
        } catch {
            ctx.status = 400;
            ctx.body = {success: false};
        }
    });
}
