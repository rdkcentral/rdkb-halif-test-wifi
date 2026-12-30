/* Compatibility declarations for APIs exported by framework/HAL providers.
 * Include after wifi_hal.h and wifi_hal_rdk_framework.h.
 * These match the bundled framework contract. They do not supply a fallback
 * implementation: the selected libraries must resolve both symbols.
 */
#ifndef ONEWIFI_BSP_COMPAT_H
#define ONEWIFI_BSP_COMPAT_H

extern INT wifi_hal_setRadioOperatingParameters(
    wifi_radio_index_t index, wifi_radio_operationParam_t *operationParam);
extern INT wifi_setGASConfiguration(
    UINT advertisementID, wifi_GASConfiguration_t *input_struct);

#endif
