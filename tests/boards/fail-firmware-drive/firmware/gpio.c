/* The pins set up as pins.h maps them, by STM32's HAL. */
#include "pins.h"
#include "stm32g0xx_hal.h"

void pins_init(void)
{
    GPIO_InitTypeDef g = {0};

    g.Pin = LED_Pin;
    g.Mode = GPIO_MODE_OUTPUT_PP;
    HAL_GPIO_Init(LED_GPIO_Port, &g);
    g.Pin = BTN_Pin;
    g.Mode = GPIO_MODE_OUTPUT_PP;
    HAL_GPIO_Init(BTN_GPIO_Port, &g);
    g.Pin = VSENSE_Pin;
    g.Mode = GPIO_MODE_ANALOG;
    HAL_GPIO_Init(VSENSE_GPIO_Port, &g);
    g.Pin = UART1_TX_Pin;
    g.Mode = GPIO_MODE_AF_PP;
    g.Alternate = GPIO_AF0_USART1;
    HAL_GPIO_Init(UART1_TX_GPIO_Port, &g);
    g.Pin = UART1_RX_Pin;
    g.Mode = GPIO_MODE_AF_PP;
    g.Alternate = GPIO_AF0_USART1;
    HAL_GPIO_Init(UART1_RX_GPIO_Port, &g);
}
