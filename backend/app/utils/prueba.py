class prueba:
    def only_pairs(num:list[int]) -> list[int]:
        pairs = []
        for i in num:
            if i%2== 0:
                pairs.append(i)
        return pairs

    def how_many_vocals(string:str) -> int:
        count = 0
        for char in string:
            if char.lower() in "aeiou":
                count += 1
        return count

    def mayor_age(people:list[(str,int)]) -> list[str]:
        adultos = []
        for i in people:
            if i[1] > 18:
                adultos.append(i[0])
        return adultos
        
    def cant_numbers_repeated(num:list[int]) -> dict[int,int]:
        suma={}
        for i in num:
            suma[i] += 1
        return suma

    class Usuario:
        '''Esta diferencia (raise vs return) es conceptualmente importante: raise dice "este error es responsabilidad de quien me llama", return dice "yo mismo resuelvo el caso". En una API, normalmente el manejo de excepciones se hace en una capa más alta (middleware/error handler), así que entender cuándo relanzar y cuándo resolver ahí mismo es justo el tipo de criterio que van a evaluar.'''
        nombre:str
        edad:int

        def __init__(self, nombre:str, edad:int) -> None:
            self.nombre = nombre
            self.edad = edad

        def es_mayor_de_edad(self) -> bool:
            return self.edad >= 18
            
        def div_two_nums(a:int,b:inr):
            try:
                return a/b
            except ZeroDivisionError:
                return Exception("No se puede dividir por cero")